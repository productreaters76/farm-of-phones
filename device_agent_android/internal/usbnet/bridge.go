// Package usbnet implements a zero-Wi-Fi, zero-VPN virtual Ethernet (`eth9` TRANSPORT_ETHERNET)
// internet bridge inside rooted Android (KernelSU-Next), tunneling DNS + TCP over `adb reverse`.
package usbnet

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"io"
	"net"
	"os/exec"
	"sync"
	"syscall"
	"time"
	"unsafe"
)

const (
	frameTCPConnect = 0x01
	frameDNSQuery   = 0x02

	soOriginalDst = 80 // Linux SOL_IP SO_ORIGINAL_DST

	ethIfaceName  = "eth9"
	peerIfaceName = "veth_pf9"
	gatewayIPStr  = "10.254.200.1"
	clientIPStr   = "10.254.200.2"
	subnetCIDR    = "10.254.200.0/24"
	redirTCPPort  = 10809
)

var dhcpMagicCookie = []byte{0x63, 0x82, 0x53, 0x63}

// BuildDhcpv4Reply constructs a DHCPOFFER or DHCPACK packet for Android's EthernetTracker IpClient.
func BuildDhcpv4Reply(req []byte, serverIP, clientIP, mask net.IP) ([]byte, bool) {
	if len(req) < 240 || req[0] != 1 {
		return nil, false
	}
	if !bytes.Equal(req[236:240], dhcpMagicCookie) {
		return nil, false
	}

	var msgType byte
	opts := req[240:]
	for i := 0; i < len(opts); {
		code := opts[i]
		if code == 255 {
			break
		}
		if code == 0 {
			i++
			continue
		}
		if i+1 >= len(opts) {
			break
		}
		l := int(opts[i+1])
		if i+2+l > len(opts) {
			break
		}
		if code == 53 && l >= 1 {
			msgType = opts[i+2]
		}
		i += 2 + l
	}

	var replyType byte
	switch msgType {
	case 1: // DHCPDISCOVER -> DHCPOFFER
		replyType = 2
	case 3: // DHCPREQUEST -> DHCPACK
		replyType = 5
	default:
		return nil, false
	}

	srv4 := serverIP.To4()
	cli4 := clientIP.To4()
	msk4 := mask.To4()
	if srv4 == nil || cli4 == nil || msk4 == nil {
		return nil, false
	}

	resp := make([]byte, 240, 312)
	resp[0] = 2        // BOOTREPLY
	resp[1] = req[1]   // htype
	resp[2] = req[2]   // hlen
	resp[3] = 0        // hops
	copy(resp[4:8], req[4:8])     // xid
	copy(resp[10:12], req[10:12]) // flags
	copy(resp[16:20], cli4)       // yiaddr
	copy(resp[20:24], srv4)       // siaddr
	copy(resp[28:44], req[28:44]) // chaddr
	copy(resp[236:240], dhcpMagicCookie)

	// Option 53: DHCP Message Type
	resp = append(resp, 53, 1, replyType)
	// Option 54: DHCP Server Identifier
	resp = append(resp, 54, 4)
	resp = append(resp, srv4...)
	// Option 51: IP Address Lease Time (86400s)
	resp = append(resp, 51, 4, 0x00, 0x01, 0x51, 0x80)
	// Option 1: Subnet Mask
	resp = append(resp, 1, 4)
	resp = append(resp, msk4...)
	// Option 3: Router (Default Gateway)
	resp = append(resp, 3, 4)
	resp = append(resp, srv4...)
	// Option 6: DNS Server
	resp = append(resp, 6, 4)
	resp = append(resp, srv4...)
	// End option
	resp = append(resp, 255)
	if len(resp) < 300 {
		resp = append(resp, make([]byte, 300-len(resp))...)
	}
	return resp, true
}

type Bridge struct {
	relayAddr string
	dhcpFD    int
	dnsUDP    net.PacketConn
	dnsTCP    net.Listener
	tcpRedir  net.Listener
	closed    chan struct{}
	closeOnce sync.Once
}

func runShellSetup(script string) error {
	out, err := exec.Command("sh", "-c", script).CombinedOutput()
	if err != nil {
		return fmt.Errorf("%w: %s", err, string(out))
	}
	return nil
}

// StartUsbEthernetBridge brings up `eth9` (`TRANSPORT_ETHERNET`, `NOT_VPN`), DHCPv4, DNS, and NAT redirect.
func StartUsbEthernetBridge(relayAddr string) (*Bridge, error) {
	cleanupScript := fmt.Sprintf(`
iptables -t nat -D OUTPUT -j PF_USB_NET 2>/dev/null || true
iptables -t nat -F PF_USB_NET 2>/dev/null || true
iptables -t nat -X PF_USB_NET 2>/dev/null || true
iptables -D OUTPUT -p udp --dport 443 -j REJECT 2>/dev/null || true
ip rule del pref 90 to %s lookup main 2>/dev/null || true
ip link del %s 2>/dev/null || true
`, subnetCIDR, ethIfaceName)
	_ = runShellSetup(cleanupScript)

	initScript := fmt.Sprintf(`
set -e
ip link add %s type veth peer name %s
sysctl -w net.ipv6.conf.%s.disable_ipv6=1 >/dev/null 2>&1 || true
sysctl -w net.ipv6.conf.%s.disable_ipv6=1 >/dev/null 2>&1 || true
ip addr add %s/24 dev %s
ip link set %s up
ip link set %s up
ip rule add pref 90 to %s lookup main 2>/dev/null || true
`, ethIfaceName, peerIfaceName, ethIfaceName, peerIfaceName, gatewayIPStr, peerIfaceName, peerIfaceName, ethIfaceName, subnetCIDR)
	if err := runShellSetup(initScript); err != nil {
		return nil, fmt.Errorf("veth setup failed: %w", err)
	}

	dhcpFD, err := openDhcpSocket(peerIfaceName)
	if err != nil {
		_ = runShellSetup(cleanupScript)
		return nil, fmt.Errorf("dhcp socket failed: %w", err)
	}

	dnsUDP, err := net.ListenPacket("udp4", gatewayIPStr+":53")
	if err != nil {
		_ = syscall.Close(dhcpFD)
		_ = runShellSetup(cleanupScript)
		return nil, fmt.Errorf("dns udp listen failed: %w", err)
	}

	dnsTCP, err := net.Listen("tcp4", gatewayIPStr+":53")
	if err != nil {
		_ = dnsUDP.Close()
		_ = syscall.Close(dhcpFD)
		_ = runShellSetup(cleanupScript)
		return nil, fmt.Errorf("dns tcp listen failed: %w", err)
	}

	tcpRedir, err := net.Listen("tcp4", fmt.Sprintf("0.0.0.0:%d", redirTCPPort))
	if err != nil {
		_ = dnsTCP.Close()
		_ = dnsUDP.Close()
		_ = syscall.Close(dhcpFD)
		_ = runShellSetup(cleanupScript)
		return nil, fmt.Errorf("tcp redirect listen failed: %w", err)
	}

	natScript := fmt.Sprintf(`
set -e
iptables -t nat -N PF_USB_NET
iptables -t nat -A PF_USB_NET -d 127.0.0.0/8 -j RETURN
iptables -t nat -A PF_USB_NET -d %s -j RETURN
iptables -t nat -A PF_USB_NET -p tcp -j REDIRECT --to-ports %d
iptables -t nat -A OUTPUT -j PF_USB_NET
iptables -I OUTPUT 1 -p udp --dport 443 -j REJECT
`, subnetCIDR, redirTCPPort)
	if err := runShellSetup(natScript); err != nil {
		_ = tcpRedir.Close()
		_ = dnsTCP.Close()
		_ = dnsUDP.Close()
		_ = syscall.Close(dhcpFD)
		_ = runShellSetup(cleanupScript)
		return nil, fmt.Errorf("iptables nat setup failed: %w", err)
	}

	b := &Bridge{
		relayAddr: relayAddr,
		dhcpFD:    dhcpFD,
		dnsUDP:    dnsUDP,
		dnsTCP:    dnsTCP,
		tcpRedir:  tcpRedir,
		closed:    make(chan struct{}),
	}
	go b.serveDHCP()
	go b.serveDNSUDP()
	go b.serveDNSTCP()
	go b.serveTCPRedirect()
	return b, nil
}

func openDhcpSocket(iface string) (int, error) {
	fd, err := syscall.Socket(syscall.AF_INET, syscall.SOCK_DGRAM, syscall.IPPROTO_UDP)
	if err != nil {
		return -1, err
	}
	_ = syscall.SetsockoptInt(fd, syscall.SOL_SOCKET, syscall.SO_REUSEADDR, 1)
	_ = syscall.SetsockoptInt(fd, syscall.SOL_SOCKET, syscall.SO_BROADCAST, 1)
	if err := syscall.SetsockoptString(fd, syscall.SOL_SOCKET, syscall.SO_BINDTODEVICE, iface); err != nil {
		_ = syscall.Close(fd)
		return -1, err
	}
	if err := syscall.Bind(fd, &syscall.SockaddrInet4{Port: 67}); err != nil {
		_ = syscall.Close(fd)
		return -1, err
	}
	return fd, nil
}

func (b *Bridge) serveDHCP() {
	srvIP := net.ParseIP(gatewayIPStr)
	cliIP := net.ParseIP(clientIPStr)
	mask := net.IPv4(255, 255, 255, 0)
	buf := make([]byte, 1500)
	bcast := &syscall.SockaddrInet4{Port: 68, Addr: [4]byte{255, 255, 255, 255}}

	for {
		n, _, err := syscall.Recvfrom(b.dhcpFD, buf, 0)
		if err != nil {
			select {
			case <-b.closed:
				return
			default:
				continue
			}
		}
		if reply, ok := BuildDhcpv4Reply(buf[:n], srvIP, cliIP, mask); ok {
			_ = syscall.Sendto(b.dhcpFD, reply, 0, bcast)
		}
	}
}

func (b *Bridge) forwardDNSOverRelay(query []byte) ([]byte, error) {
	if len(query) == 0 || len(query) > 4096 {
		return nil, fmt.Errorf("invalid dns length")
	}
	conn, err := net.DialTimeout("tcp4", b.relayAddr, 4*time.Second)
	if err != nil {
		return nil, err
	}
	defer func() { _ = conn.Close() }()
	_ = conn.SetDeadline(time.Now().Add(4 * time.Second))

	hdr := []byte{frameDNSQuery, byte(len(query) >> 8), byte(len(query))}
	if _, err := conn.Write(append(hdr, query...)); err != nil {
		return nil, err
	}
	var lenBuf [2]byte
	if _, err := io.ReadFull(conn, lenBuf[:]); err != nil {
		return nil, err
	}
	respLen := int(binary.BigEndian.Uint16(lenBuf[:]))
	if respLen == 0 || respLen > 8192 {
		return nil, fmt.Errorf("empty dns reply")
	}
	resp := make([]byte, respLen)
	if _, err := io.ReadFull(conn, resp); err != nil {
		return nil, err
	}
	return resp, nil
}

func (b *Bridge) serveDNSUDP() {
	buf := make([]byte, 4096)
	for {
		n, addr, err := b.dnsUDP.ReadFrom(buf)
		if err != nil {
			return
		}
		q := make([]byte, n)
		copy(q, buf[:n])
		go func(pkt []byte, clientAddr net.Addr) {
			if resp, rErr := b.forwardDNSOverRelay(pkt); rErr == nil {
				_, _ = b.dnsUDP.WriteTo(resp, clientAddr)
			}
		}(q, addr)
	}
}

func (b *Bridge) serveDNSTCP() {
	for {
		conn, err := b.dnsTCP.Accept()
		if err != nil {
			return
		}
		go func(c net.Conn) {
			defer func() { _ = c.Close() }()
			_ = c.SetDeadline(time.Now().Add(5 * time.Second))
			var lenBuf [2]byte
			if _, err := io.ReadFull(c, lenBuf[:]); err != nil {
				return
			}
			qLen := int(binary.BigEndian.Uint16(lenBuf[:]))
			if qLen == 0 || qLen > 4096 {
				return
			}
			q := make([]byte, qLen)
			if _, err := io.ReadFull(c, q); err != nil {
				return
			}
			resp, err := b.forwardDNSOverRelay(q)
			if err != nil {
				return
			}
			var outHdr [2]byte
			binary.BigEndian.PutUint16(outHdr[:], uint16(len(resp)))
			_, _ = c.Write(append(outHdr[:], resp...))
		}(conn)
	}
}

func getOriginalDst(tcpConn *net.TCPConn) (string, error) {
	rawConn, err := tcpConn.SyscallConn()
	if err != nil {
		return "", err
	}
	var addr [16]byte
	var sockErr error
	ctrlErr := rawConn.Control(func(fd uintptr) {
		addrLen := uint32(len(addr))
		_, _, errno := syscall.Syscall6(
			syscall.SYS_GETSOCKOPT,
			fd,
			uintptr(syscall.SOL_IP),
			uintptr(soOriginalDst),
			uintptr(unsafe.Pointer(&addr[0])),
			uintptr(unsafe.Pointer(&addrLen)),
			0,
		)
		if errno != 0 {
			sockErr = errno
		}
	})
	if ctrlErr != nil {
		return "", ctrlErr
	}
	if sockErr != nil {
		return "", sockErr
	}
	port := binary.BigEndian.Uint16(addr[2:4])
	ip := net.IPv4(addr[4], addr[5], addr[6], addr[7])
	if ip.IsLoopback() && int(port) == redirTCPPort {
		return "", fmt.Errorf("loopback self-redirect loop avoided")
	}
	return fmt.Sprintf("%s:%d", ip.String(), port), nil
}

func (b *Bridge) serveTCPRedirect() {
	for {
		conn, err := b.tcpRedir.Accept()
		if err != nil {
			return
		}
		tcpConn, ok := conn.(*net.TCPConn)
		if !ok {
			_ = conn.Close()
			continue
		}
		go b.handleRedirectedTCP(tcpConn)
	}
}

func (b *Bridge) handleRedirectedTCP(client *net.TCPConn) {
	defer func() { _ = client.Close() }()
	target, err := getOriginalDst(client)
	if err != nil {
		return
	}

	relay, err := net.DialTimeout("tcp4", b.relayAddr, 8*time.Second)
	if err != nil {
		return
	}
	defer func() { _ = relay.Close() }()

	targetBytes := []byte(target)
	hdr := []byte{frameTCPConnect, byte(len(targetBytes) >> 8), byte(len(targetBytes))}
	_ = relay.SetWriteDeadline(time.Now().Add(8 * time.Second))
	if _, err := relay.Write(append(hdr, targetBytes...)); err != nil {
		return
	}
	_ = relay.SetWriteDeadline(time.Time{})

	var status [1]byte
	_ = relay.SetReadDeadline(time.Now().Add(10 * time.Second))
	if _, err := io.ReadFull(relay, status[:]); err != nil || status[0] != 0x00 {
		return
	}
	_ = relay.SetReadDeadline(time.Time{})

	done := make(chan struct{}, 2)
	go func() {
		_, _ = io.Copy(relay, client)
		if tc, ok := relay.(*net.TCPConn); ok {
			_ = tc.CloseWrite()
		}
		done <- struct{}{}
	}()
	go func() {
		_, _ = io.Copy(client, relay)
		_ = client.CloseWrite()
		done <- struct{}{}
	}()
	<-done
	<-done
}

func (b *Bridge) Close() error {
	b.closeOnce.Do(func() {
		close(b.closed)
		_ = b.tcpRedir.Close()
		_ = b.dnsTCP.Close()
		_ = b.dnsUDP.Close()
		_ = syscall.Close(b.dhcpFD)
		cleanupScript := fmt.Sprintf(`
iptables -t nat -D OUTPUT -j PF_USB_NET 2>/dev/null || true
iptables -t nat -F PF_USB_NET 2>/dev/null || true
iptables -t nat -X PF_USB_NET 2>/dev/null || true
iptables -D OUTPUT -p udp --dport 443 -j REJECT 2>/dev/null || true
ip rule del pref 90 to %s lookup main 2>/dev/null || true
ip link del %s 2>/dev/null || true
`, subnetCIDR, ethIfaceName)
		_ = runShellSetup(cleanupScript)
	})
	return nil
}
