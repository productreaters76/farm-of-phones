// Package pfdp implements PFDP/1.0 JSON envelopes, 17-byte PFVF binary frame packing,
// and a zero-dependency RFC 6455 WebSocket client (ws:// and wss:// with token auth).
package pfdp

import (
	"bufio"
	"crypto/rand"
	"crypto/sha1"
	"crypto/tls"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/url"
	"strings"
	"sync"
	"time"
)

const (
	Version        = "PFDP/1.0"
	PfvfHeaderSize = 17

	CodecJPEG uint8 = 0x01
	CodecH264 uint8 = 0x02
	CodecPNG  uint8 = 0x03
	CodecSVG  uint8 = 0x04
)

type Envelope struct {
	Protocol    string          `json:"protocol"`
	MsgID       string          `json:"msg_id"`
	TimestampMs int64           `json:"timestamp_ms"`
	DeviceID    string          `json:"device_id"`
	Type        string          `json:"type"`
	Payload     json.RawMessage `json:"payload"`
}

type ScreenInfo struct {
	Width      int `json:"width"`
	Height     int `json:"height"`
	DensityDpi int `json:"density_dpi"`
}

type DeviceHelloPayload struct {
	Model          string     `json:"model"`
	AndroidVersion string     `json:"android_version"`
	Screen         ScreenInfo `json:"screen"`
	Capabilities   []string   `json:"capabilities"`
	RootProvider   string     `json:"root_provider,omitempty"`
	BatteryLevel   int        `json:"battery_level"`
	CurrentPackage string     `json:"current_package"`
	NodeOrigin     string     `json:"node_origin"`
}

// EncodePfvfFrame packs a 17-byte big-endian PFVF binary video frame (`PFVF` + codec + w + h + ts + payload).
func EncodePfvfFrame(codec uint8, width, height uint16, timestampMs uint64, payload []byte) ([]byte, error) {
	if width == 0 || height == 0 {
		return nil, fmt.Errorf("invalid PFVF dimensions %dx%d", width, height)
	}
	if len(payload) == 0 {
		return nil, errors.New("PFVF payload cannot be empty")
	}
	out := make([]byte, PfvfHeaderSize+len(payload))
	copy(out[0:4], []byte("PFVF"))
	out[4] = codec
	binary.BigEndian.PutUint16(out[5:7], width)
	binary.BigEndian.PutUint16(out[7:9], height)
	binary.BigEndian.PutUint64(out[9:17], timestampMs)
	copy(out[17:], payload)
	return out, nil
}

// WsClient is a lightweight RFC 6455 WebSocket client requiring zero third-party Go modules.
type WsClient struct {
	conn   net.Conn
	reader *bufio.Reader
	writeM sync.Mutex
}

func DialWebSocket(rawURL string, bearerToken string, timeout time.Duration) (*WsClient, error) {
	u, err := url.Parse(rawURL)
	if err != nil {
		return nil, fmt.Errorf("parse ws url: %w", err)
	}
	host := u.Host
	if !strings.Contains(host, ":") {
		if u.Scheme == "wss" {
			host += ":443"
		} else {
			host += ":80"
		}
	}

	var conn net.Conn
	dialer := &net.Dialer{Timeout: timeout}
	if u.Scheme == "wss" {
		conn, err = tls.DialWithDialer(dialer, "tcp", host, &tls.Config{ServerName: u.Hostname()})
	} else {
		conn, err = dialer.Dial("tcp", host)
	}
	if err != nil {
		return nil, fmt.Errorf("dial %s: %w", host, err)
	}

	nonce := make([]byte, 16)
	if _, err := rand.Read(nonce); err != nil {
		_ = conn.Close()
		return nil, err
	}
	wsKey := base64.StdEncoding.EncodeToString(nonce)
	reqPath := u.RequestURI()
	if reqPath == "" {
		reqPath = "/"
	}

	var req strings.Builder
	fmt.Fprintf(&req, "GET %s HTTP/1.1\r\n", reqPath)
	fmt.Fprintf(&req, "Host: %s\r\n", u.Host)
	req.WriteString("Upgrade: websocket\r\n")
	req.WriteString("Connection: Upgrade\r\n")
	fmt.Fprintf(&req, "Sec-WebSocket-Key: %s\r\n", wsKey)
	req.WriteString("Sec-WebSocket-Version: 13\r\n")
	if bearerToken != "" {
		fmt.Fprintf(&req, "Authorization: Bearer %s\r\n", bearerToken)
	}
	req.WriteString("\r\n")

	if _, err := conn.Write([]byte(req.String())); err != nil {
		_ = conn.Close()
		return nil, err
	}

	br := bufio.NewReaderSize(conn, 64*1024)
	statusLine, err := br.ReadString('\n')
	if err != nil {
		_ = conn.Close()
		return nil, fmt.Errorf("handshake read failed: %w", err)
	}
	if !strings.Contains(statusLine, "101") {
		_ = conn.Close()
		return nil, fmt.Errorf("websocket upgrade rejected: %s", strings.TrimSpace(statusLine))
	}

	var acceptHdr string
	for {
		line, err := br.ReadString('\n')
		if err != nil {
			_ = conn.Close()
			return nil, err
		}
		trimmed := strings.TrimSpace(line)
		if trimmed == "" {
			break
		}
		if strings.HasPrefix(strings.ToLower(trimmed), "sec-websocket-accept:") {
			acceptHdr = strings.TrimSpace(trimmed[len("sec-websocket-accept:"):])
		}
	}

	h := sha1.New()
	h.Write([]byte(wsKey + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"))
	expectedAccept := base64.StdEncoding.EncodeToString(h.Sum(nil))
	if acceptHdr != expectedAccept {
		_ = conn.Close()
		return nil, fmt.Errorf("invalid Sec-WebSocket-Accept: got %q", acceptHdr)
	}

	return &WsClient{conn: conn, reader: br}, nil
}

func (c *WsClient) writeFrame(opcode byte, payload []byte) error {
	c.writeM.Lock()
	defer c.writeM.Unlock()

	var maskKey [4]byte
	if _, err := rand.Read(maskKey[:]); err != nil {
		return err
	}

	length := len(payload)
	header := make([]byte, 0, 14)
	header = append(header, 0x80|opcode) // FIN=1
	if length <= 125 {
		header = append(header, 0x80|byte(length))
	} else if length <= 65535 {
		header = append(header, 0x80|126, byte(length>>8), byte(length))
	} else {
		header = append(header, 0x80|127)
		var ext [8]byte
		binary.BigEndian.PutUint64(ext[:], uint64(length))
		header = append(header, ext[:]...)
	}
	header = append(header, maskKey[:]...)

	masked := make([]byte, length)
	for i := 0; i < length; i++ {
		masked[i] = payload[i] ^ maskKey[i%4]
	}

	if _, err := c.conn.Write(header); err != nil {
		return err
	}
	if length > 0 {
		if _, err := c.conn.Write(masked); err != nil {
			return err
		}
	}
	return nil
}

func (c *WsClient) SendText(text string) error {
	return c.writeFrame(0x01, []byte(text))
}

func (c *WsClient) SendBinary(data []byte) error {
	return c.writeFrame(0x02, data)
}

func (c *WsClient) ReadMessage() (opcode byte, payload []byte, err error) {
	for {
		var hdr [2]byte
		if _, err := io.ReadFull(c.reader, hdr[:]); err != nil {
			return 0, nil, err
		}
		op := hdr[0] & 0x0f
		masked := (hdr[1] & 0x80) != 0
		length := uint64(hdr[1] & 0x7f)

		if length == 126 {
			var ext [2]byte
			if _, err := io.ReadFull(c.reader, ext[:]); err != nil {
				return 0, nil, err
			}
			length = uint64(binary.BigEndian.Uint16(ext[:]))
		} else if length == 127 {
			var ext [8]byte
			if _, err := io.ReadFull(c.reader, ext[:]); err != nil {
				return 0, nil, err
			}
			length = binary.BigEndian.Uint64(ext[:])
		}

		var maskKey [4]byte
		if masked {
			if _, err := io.ReadFull(c.reader, maskKey[:]); err != nil {
				return 0, nil, err
			}
		}

		data := make([]byte, length)
		if length > 0 {
			if _, err := io.ReadFull(c.reader, data); err != nil {
				return 0, nil, err
			}
		}
		if masked {
			for i := uint64(0); i < length; i++ {
				data[i] ^= maskKey[i%4]
			}
		}

		switch op {
		case 0x08: // Close
			return op, nil, io.EOF
		case 0x09: // Ping -> reply Pong
			_ = c.writeFrame(0x0a, data)
			continue
		case 0x0a: // Pong
			continue
		default:
			return op, data, nil
		}
	}
}

func (c *WsClient) Close() error {
	_ = c.writeFrame(0x08, nil)
	return c.conn.Close()
}
