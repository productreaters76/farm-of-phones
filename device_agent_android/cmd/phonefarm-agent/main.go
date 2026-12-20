// phonefarm-agent is the static linux/arm64 on-device Root daemon for Track B ("With Phone").
// Runs directly on Google Pixel 10 / 7 / 6a under KernelSU-Next, registers /dev/uinput
// Multi-Touch Type B capacitive input, and connects to PhoneFarm Core over PFDP/1.0 (ws/wss).
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/pfdp"
	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/uinput"
)

var wmSizeRe = regexp.MustCompile(`(\d+)x(\d+)`)

type touchPathCmd struct {
	GestureKind string              `json:"gesture_kind"`
	Points      []uinput.TouchPoint `json:"points"`
}

type keystrokeItem struct {
	Char          string `json:"char"`
	DelayBeforeMs int    `json:"delay_before_ms"`
	HoldMs        int    `json:"hold_ms"`
}

type typeSeqCmd struct {
	Keystrokes []keystrokeItem `json:"keystrokes"`
}

type appLaunchCmd struct {
	Package    string `json:"package"`
	ScreenHint string `json:"screen_hint"`
}

type keyEventCmd struct {
	Key string `json:"key"`
}

func readAndroidProp(prop, fallback string) string {
	out, err := exec.Command("getprop", prop).Output()
	if err != nil {
		return fallback
	}
	v := strings.TrimSpace(string(out))
	if v == "" {
		return fallback
	}
	return v
}

func detectScreenSize(defaultW, defaultH int) (int, int) {
	out, err := exec.Command("wm", "size").Output()
	if err != nil {
		return defaultW, defaultH
	}
	m := wmSizeRe.FindStringSubmatch(string(out))
	if len(m) == 3 {
		w, errW := strconv.Atoi(m[1])
		h, errH := strconv.Atoi(m[2])
		if errW == nil && errH == nil && w > 0 && h > 0 {
			return w, h
		}
	}
	return defaultW, defaultH
}

func capturePngFrame(width, height int, dryRun bool) ([]byte, error) {
	if dryRun {
		svg := fmt.Sprintf(
			`<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d"><text x="120" y="400">On-Device Agent Ready</text></svg>`,
			width, height,
		)
		return pfdp.EncodePfvfFrame(pfdp.CodecSVG, uint16(width), uint16(height), uint64(time.Now().UnixMilli()), []byte(svg))
	}
	raw, err := exec.Command("screencap", "-p").Output()
	if err != nil || len(raw) == 0 {
		return nil, fmt.Errorf("screencap failed: %w", err)
	}
	return pfdp.EncodePfvfFrame(pfdp.CodecPNG, uint16(width), uint16(height), uint64(time.Now().UnixMilli()), raw)
}

func sendAck(ws *pfdp.WsClient, deviceID, correlationID, status, errMsg string, durMs int64) error {
	ackPayload := map[string]any{
		"correlation_id": correlationID,
		"status":         status,
		"duration_ms":    durMs,
	}
	if errMsg != "" {
		ackPayload["error_message"] = errMsg
	}
	payloadBytes, _ := json.Marshal(ackPayload)
	env := pfdp.Envelope{
		Protocol:    pfdp.Version,
		MsgID:       fmt.Sprintf("ack-%d", time.Now().UnixNano()),
		TimestampMs: time.Now().UnixMilli(),
		DeviceID:    deviceID,
		Type:        "response.ack",
		Payload:     payloadBytes,
	}
	raw, _ := json.Marshal(env)
	return ws.SendText(string(raw))
}

func main() {
	serverURL := flag.String("server-url", os.Getenv("PHONEFARM_SERVER_WS_URL"), "PFDP/1.0 server ws:// or wss:// URL")
	deviceID := flag.String("device-id", os.Getenv("PHONEFARM_DEVICE_ID"), "Unique physical phone ID")
	token := flag.String("token", os.Getenv("PHONEFARM_AGENT_TOKEN"), "Optional bearer token for remote stands")
	uinputPath := flag.String("uinput-path", "/dev/uinput", "Path to Linux kernel uinput character device")
	dryRunSink := flag.String("dry-run-sink", "", "Write binary struct input_event packets to file instead of /dev/uinput (for local CI tests)")
	once := flag.Bool("once", false, "Exit after first WebSocket session (for automated E2E tests)")
	widthFlag := flag.Int("width", 1080, "Fallback screen width")
	heightFlag := flag.Int("height", 2424, "Fallback screen height (Google Pixel 10 default)")
	flag.Parse()

	if *serverURL == "" {
		*serverURL = "ws://127.0.0.1:8765/ws/device"
	}
	if *deviceID == "" {
		*deviceID = "pixel-physical-01"
	}

	isDry := *dryRunSink != ""
	screenW, screenH := *widthFlag, *heightFlag
	model := "Google Pixel 10"
	androidVer := "16"
	if !isDry {
		screenW, screenH = detectScreenSize(*widthFlag, *heightFlag)
		model = readAndroidProp("ro.product.model", model)
		androidVer = readAndroidProp("ro.build.version.release", androidVer)
	}

	var kernelTouch *uinput.KernelTouchDevice
	if !isDry {
		dev, err := uinput.OpenKernelTouchDevice(*uinputPath, int32(screenW), int32(screenH))
		if err != nil {
			log.Fatalf("failed to initialize /dev/uinput touchscreen (root KernelSU required): %v", err)
		}
		kernelTouch = dev
		defer func() { _ = kernelTouch.Close() }()
	}

	for {
		err := runSession(*serverURL, *deviceID, *token, model, androidVer, screenW, screenH, kernelTouch, *dryRunSink)
		if *once {
			if err != nil {
				log.Printf("session ended: %v", err)
			}
			return
		}
		log.Printf("PFDP session disconnected (%v), reconnecting in 2s...", err)
		time.Sleep(2 * time.Second)
	}
}

func runSession(
	serverURL, deviceID, token, model, androidVer string,
	screenW, screenH int,
	kernelTouch *uinput.KernelTouchDevice,
	dryRunSink string,
) error {
	ws, err := pfdp.DialWebSocket(serverURL, token, 10*time.Second)
	if err != nil {
		return err
	}
	defer func() { _ = ws.Close() }()

	hello := pfdp.DeviceHelloPayload{
		Model:          model,
		AndroidVersion: androidVer,
		Screen:         pfdp.ScreenInfo{Width: screenW, Height: screenH, DensityDpi: 420},
		Capabilities:   []string{"uinput_native", "uinput_touch", "ui_hierarchy", "png_stream"},
		RootProvider:   "KernelSU-Next+SUSFS",
		BatteryLevel:   80,
		NodeOrigin:     "on_device_root_agent",
	}
	helloBytes, _ := json.Marshal(hello)
	helloEnv := pfdp.Envelope{
		Protocol:    pfdp.Version,
		MsgID:       fmt.Sprintf("hello-%d", time.Now().UnixNano()),
		TimestampMs: time.Now().UnixMilli(),
		DeviceID:    deviceID,
		Type:        "event.device.hello",
		Payload:     helloBytes,
	}
	rawHello, _ := json.Marshal(helloEnv)
	if err := ws.SendText(string(rawHello)); err != nil {
		return err
	}

	if frame, err := capturePngFrame(screenW, screenH, dryRunSink != ""); err == nil {
		_ = ws.SendBinary(frame)
	}

	var trackingSeq int32 = 200
	for {
		op, msg, err := ws.ReadMessage()
		if err != nil {
			return err
		}
		if op != 0x01 {
			continue
		}
		t0 := time.Now()
		var env pfdp.Envelope
		if err := json.Unmarshal(msg, &env); err != nil {
			continue
		}

		var cmdErr error
		switch env.Type {
		case "command.input.touch_path":
			var cmd touchPathCmd
			if err := json.Unmarshal(env.Payload, &cmd); err != nil {
				cmdErr = err
			} else if dryRunSink != "" {
				var buf bytes.Buffer
				trackingSeq++
				cmdErr = uinput.ReplayToWriter(&buf, cmd.Points, int32(screenW), int32(screenH), trackingSeq, false)
				if cmdErr == nil {
					f, fErr := os.OpenFile(dryRunSink, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
					if fErr == nil {
						_, _ = f.Write(buf.Bytes())
						_ = f.Close()
					}
				}
			} else if kernelTouch != nil {
				cmdErr = kernelTouch.InjectTrajectory(cmd.Points)
			}

		case "command.app.launch":
			var cmd appLaunchCmd
			if err := json.Unmarshal(env.Payload, &cmd); err == nil && dryRunSink == "" {
				if cmd.Package == "com.android.settings" && cmd.ScreenHint == "accounts_add_google" {
					cmdErr = exec.Command("am", "start", "-a", "android.settings.ADD_ACCOUNT_SETTINGS").Run()
				} else {
					cmdErr = exec.Command("monkey", "-p", cmd.Package, "-c", "android.intent.category.LAUNCHER", "1").Run()
				}
			}

		case "command.input.type_sequence":
			var cmd typeSeqCmd
			if err := json.Unmarshal(env.Payload, &cmd); err == nil && dryRunSink == "" {
				for _, ks := range cmd.Keystrokes {
					if ks.DelayBeforeMs > 0 {
						time.Sleep(time.Duration(ks.DelayBeforeMs) * time.Millisecond)
					}
					ch := ks.Char
					if ch == " " {
						ch = "%s"
					}
					_ = exec.Command("input", "text", ch).Run()
				}
			}

		case "command.input.key_event":
			var cmd keyEventCmd
			if err := json.Unmarshal(env.Payload, &cmd); err == nil && dryRunSink == "" {
				code := "KEYCODE_HOME"
				if cmd.Key == "back" {
					code = "KEYCODE_BACK"
				} else if cmd.Key == "enter" {
					code = "KEYCODE_ENTER"
				}
				cmdErr = exec.Command("input", "keyevent", code).Run()
			}
		}

		dur := time.Since(t0).Milliseconds()
		if cmdErr != nil {
			_ = sendAck(ws, deviceID, env.MsgID, "error", cmdErr.Error(), dur)
		} else {
			_ = sendAck(ws, deviceID, env.MsgID, "ok", "", dur)
			if frame, fErr := capturePngFrame(screenW, screenH, dryRunSink != ""); fErr == nil {
				_ = ws.SendBinary(frame)
			}
		}
	}
}
