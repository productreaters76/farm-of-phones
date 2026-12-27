// phonefarm-agent is the static linux/arm64 on-device Root daemon for Track B ("With Phone").
// Runs directly on Google Pixel 10a / 10 / 7 / 6a under KernelSU-Next, registers /dev/uinput
// Multi-Touch Type B capacitive input, types EN/RU/digits/symbols strictly via physical
// /dev/uinput key taps on Android's stock Gboard (zero `input text` and zero clipboard paste),
// streams high-FPS PFVF CodecJPEG frames via persistent `PfIme --daemon`, provides optional
// zero-Wi-Fi `eth9` USB internet bridge, and speaks PFDP/1.0 (ws/wss).
package main

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"encoding/xml"
	"flag"
	"fmt"
	"io"
	"log"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/gboard"
	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/pfdp"
	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/uinput"
	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/usbnet"
)

//go:embed pf_ime.dex
var embeddedPfImeDex []byte

var (
	wmSizeRe = regexp.MustCompile(`(\d+)x(\d+)`)
	boundsRe = regexp.MustCompile(`\[(\d+),(\d+)\]\[(\d+),(\d+)\]`)
)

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

type appStopCmd struct {
	Package   string `json:"package"`
	ClearData bool   `json:"clear_data"`
}

type appCheckInstalledCmd struct {
	Package string `json:"package"`
}

type keyEventCmd struct {
	Key string `json:"key"`
}

type uiBoundsJSON struct {
	Left   int `json:"left"`
	Top    int `json:"top"`
	Right  int `json:"right"`
	Bottom int `json:"bottom"`
}

type uiNodeJSON struct {
	NodeID      string       `json:"node_id"`
	ClassName   string       `json:"class_name"`
	ResourceID  string       `json:"resource_id"`
	Text        string       `json:"text"`
	ContentDesc string       `json:"content_desc"`
	Clickable   bool         `json:"clickable"`
	Editable    bool         `json:"editable"`
	Focused     bool         `json:"focused"`
	Checked     bool         `json:"checked"`
	Bounds      uiBoundsJSON `json:"bounds"`
}

type screenHierarchyJSON struct {
	PackageName string       `json:"package_name"`
	Nodes       []uiNodeJSON `json:"nodes"`
}

func toGboardKeystrokeSpecs(items []keystrokeItem) []gboard.KeystrokeSpec {
	out := make([]gboard.KeystrokeSpec, 0, len(items))
	for _, it := range items {
		out = append(out, gboard.KeystrokeSpec{
			Char:          it.Char,
			DelayBeforeMs: it.DelayBeforeMs,
			HoldMs:        it.HoldMs,
		})
	}
	return out
}

func parseResolvedActivityComponent(raw string) string {
	lines := strings.Split(raw, "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		line := strings.TrimSpace(lines[i])
		if line == "" || strings.HasPrefix(line, "priority=") || strings.Contains(line, "No activity found") {
			continue
		}
		if strings.Contains(line, "/") && !strings.Contains(line, " ") {
			return line
		}
	}
	return ""
}

func launchPackageMainActivity(pkg string) error {
	out, err := exec.Command("cmd", "package", "resolve-activity", "--brief", pkg).Output()
	if err == nil {
		if comp := parseResolvedActivityComponent(string(out)); comp != "" {
			return exec.Command("am", "start", "-n", comp).Run()
		}
	}
	return exec.Command("sh", "/system/bin/monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1").Run()
}

func parseUiAutomatorXML(raw []byte) (*screenHierarchyJSON, error) {
	idx := bytes.Index(raw, []byte("<?xml"))
	if idx == -1 {
		idx = bytes.Index(raw, []byte("<hierarchy"))
	}
	if idx > 0 {
		raw = raw[idx:]
	}

	dec := xml.NewDecoder(bytes.NewReader(raw))
	out := &screenHierarchyJSON{
		Nodes: make([]uiNodeJSON, 0, 32),
	}
	fallbackPkg := ""
	nodeSeq := 0
	for {
		tok, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, err
		}
		se, ok := tok.(xml.StartElement)
		if !ok || se.Name.Local != "node" {
			continue
		}

		attrs := make(map[string]string, len(se.Attr))
		for _, a := range se.Attr {
			attrs[a.Name.Local] = a.Value
		}
		pkg := attrs["package"]
		if pkg == gboard.GboardPackage {
			continue
		}

		m := boundsRe.FindStringSubmatch(attrs["bounds"])
		if len(m) != 5 {
			continue
		}
		l, _ := strconv.Atoi(m[1])
		t, _ := strconv.Atoi(m[2])
		r, _ := strconv.Atoi(m[3])
		b, _ := strconv.Atoi(m[4])
		if (r-l) < 2 || (b-t) < 2 {
			continue
		}

		if pkg != "" {
			if pkg == "com.android.systemui" {
				if fallbackPkg == "" {
					fallbackPkg = pkg
				}
			} else if out.PackageName == "" {
				out.PackageName = pkg
			}
		}
		cls := attrs["class"]
		if cls == "" {
			cls = "android.view.View"
		}
		// Disabled web inputs (`<input disabled>` -> `enabled="false"`) are read-only and never open Gboard.
		editable := (strings.Contains(cls, "EditText") || attrs["editable"] == "true") &&
			attrs["enabled"] != "false"
		desc := attrs["content-desc"]
		if desc == "" {
			desc = attrs["hint"]
		}

		out.Nodes = append(out.Nodes, uiNodeJSON{
			NodeID:      fmt.Sprintf("ondev_n_%d", nodeSeq),
			ClassName:   cls,
			ResourceID:  attrs["resource-id"],
			Text:        attrs["text"],
			ContentDesc: desc,
			Clickable:   attrs["clickable"] == "true",
			Editable:    editable,
			Focused:     attrs["focused"] == "true",
			Checked:     attrs["checked"] == "true",
			Bounds:      uiBoundsJSON{Left: l, Top: t, Right: r, Bottom: b},
		})
		nodeSeq++
	}
	if out.PackageName == "" && fallbackPkg != "" {
		out.PackageName = fallbackPkg
	}
	return out, nil
}

func isBrowserOrWebViewPackage(pkg string) bool {
	low := strings.ToLower(pkg)
	return strings.Contains(low, "chrome") ||
		strings.Contains(low, "webview") ||
		strings.Contains(low, "browser") ||
		strings.Contains(low, "firefox")
}

func needsMultiWindowFallback(h *screenHierarchyJSON) bool {
	if h == nil || len(h.Nodes) == 0 {
		return true
	}
	hasWebViewContainer := isBrowserOrWebViewPackage(h.PackageName)
	hasWebKitRoot := false
	for _, n := range h.Nodes {
		if n.ClassName == "android.webkit.WebView" {
			hasWebKitRoot = true
		}
		lowDesc := strings.ToLower(n.ContentDesc)
		if n.ContentDesc == "Web View" ||
			strings.Contains(lowDesc, "веб-просмотр") ||
			strings.Contains(lowDesc, "web view") ||
			strings.HasSuffix(n.ResourceID, ":id/compositor_view_holder") {
			hasWebViewContainer = true
		}
	}
	if hasWebViewContainer && !hasWebKitRoot && len(h.Nodes) < 36 {
		return true
	}
	return false
}

func dumpLiveHierarchy(dryRun bool) (*screenHierarchyJSON, error) {
	if dryRun {
		return &screenHierarchyJSON{
			PackageName: "com.android.settings",
			Nodes:       []uiNodeJSON{},
		}, nil
	}
	const dumpPath = "/data/local/tmp/pf_ui_dump.xml"
	const mwDumpPath = "/data/local/tmp/pf_ui_mw_dump.xml"

	// Fast primary path via persistent `PfIme --daemon` ('D'), which captures all interactive
	// windows including Chrome WebView DOM on any system locale without UiAutomation conflicts.
	if mwRaw, mwErr := gboard.DumpInteractiveWindowsXML(mwDumpPath); mwErr == nil && len(mwRaw) > 0 {
		if mwParsed, pErr := parseUiAutomatorXML(mwRaw); pErr == nil && len(mwParsed.Nodes) > 0 {
			return mwParsed, nil
		}
	}

	var h *screenHierarchyJSON
	_ = exec.Command("uiautomator", "dump", dumpPath).Run()
	if raw, err := os.ReadFile(dumpPath); err == nil && len(raw) > 0 {
		if parsed, pErr := parseUiAutomatorXML(raw); pErr == nil {
			h = parsed
		}
	}
	if needsMultiWindowFallback(h) {
		if mwRaw, mwErr := gboard.DumpInteractiveWindowsXML(mwDumpPath); mwErr == nil && len(mwRaw) > 0 {
			if mwParsed, pErr := parseUiAutomatorXML(mwRaw); pErr == nil && len(mwParsed.Nodes) > 0 {
				return mwParsed, nil
			}
		}
	}
	if h == nil {
		return &screenHierarchyJSON{Nodes: []uiNodeJSON{}}, nil
	}
	return h, nil
}

func androidKeycodeForSystemKey(key string) string {
	switch key {
	case "back":
		return "KEYCODE_BACK"
	case "enter":
		return "KEYCODE_ENTER"
	case "backspace":
		return "KEYCODE_DEL"
	default:
		return "KEYCODE_HOME"
	}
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

var screencapMu sync.Mutex

func captureLiveFrame(width, height int, dryRun bool) (frame []byte, usedDaemonJpeg bool, err error) {
	if dryRun {
		svg := fmt.Sprintf(
			`<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d"><text x="120" y="400">On-Device Agent Ready</text></svg>`,
			width, height,
		)
		f, encErr := pfdp.EncodePfvfFrame(pfdp.CodecSVG, uint16(width), uint16(height), uint64(time.Now().UnixMilli()), []byte(svg))
		return f, false, encErr
	}
	if jpgBytes, jErr := gboard.CaptureDaemonJpegFrame(); jErr == nil && len(jpgBytes) > 0 {
		f, encErr := pfdp.EncodePfvfFrame(pfdp.CodecJPEG, uint16(width), uint16(height), uint64(time.Now().UnixMilli()), jpgBytes)
		if encErr == nil {
			return f, true, nil
		}
	}
	screencapMu.Lock()
	raw, err := exec.Command("screencap", "-p").Output()
	screencapMu.Unlock()
	if err != nil || len(raw) == 0 {
		return nil, false, fmt.Errorf("screencap failed: %w", err)
	}
	f, encErr := pfdp.EncodePfvfFrame(pfdp.CodecPNG, uint16(width), uint16(height), uint64(time.Now().UnixMilli()), raw)
	return f, false, encErr
}

func sendTouchFeedback(ws *pfdp.WsClient, deviceID string, fb gboard.TouchFeedbackEvent) error {
	payloadBytes, err := json.Marshal(fb)
	if err != nil {
		return err
	}
	env := pfdp.Envelope{
		Protocol:    pfdp.Version,
		MsgID:       fmt.Sprintf("tf-%d", time.Now().UnixNano()),
		TimestampMs: time.Now().UnixMilli(),
		DeviceID:    deviceID,
		Type:        "event.input.touch_feedback",
		Payload:     payloadBytes,
	}
	raw, err := json.Marshal(env)
	if err != nil {
		return err
	}
	return ws.SendText(string(raw))
}

func sendAck(
	ws *pfdp.WsClient,
	deviceID, correlationID, status, errMsg string,
	durMs int64,
	hierarchy *screenHierarchyJSON,
	pkgInstalled *bool,
) error {
	ackPayload := map[string]any{
		"correlation_id": correlationID,
		"status":         status,
		"duration_ms":    durMs,
	}
	if errMsg != "" {
		ackPayload["error_message"] = errMsg
	}
	if hierarchy != nil {
		ackPayload["hierarchy"] = hierarchy
	}
	if pkgInstalled != nil {
		ackPayload["package_installed"] = *pkgInstalled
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

func writeDryRunTrajectory(dryRunSink string, points []uinput.TouchPoint, screenW, screenH int, trackingSeq *int32) error {
	var buf bytes.Buffer
	*trackingSeq++
	if err := uinput.ReplayToWriter(&buf, points, int32(screenW), int32(screenH), *trackingSeq, false); err != nil {
		return err
	}
	f, err := os.OpenFile(dryRunSink, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o644)
	if err != nil {
		return err
	}
	defer func() { _ = f.Close() }()
	_, err = f.Write(buf.Bytes())
	return err
}

func main() {
	serverURL := flag.String("server-url", os.Getenv("PHONEFARM_SERVER_WS_URL"), "PFDP/1.0 server ws:// or wss:// URL")
	deviceID := flag.String("device-id", os.Getenv("PHONEFARM_DEVICE_ID"), "Unique physical phone ID")
	token := flag.String("token", os.Getenv("PHONEFARM_AGENT_TOKEN"), "Optional bearer token for remote stands")
	uinputPath := flag.String("uinput-path", "/dev/uinput", "Path to Linux kernel uinput character device")
	usbNetRelay := flag.String("usb-net-relay", os.Getenv("PHONEFARM_USB_NET_RELAY"), "Optional 127.0.0.1:<port> USB internet relay over adb reverse")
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
		if err := gboard.EnsureOnDeviceGboardReady(embeddedPfImeDex); err != nil {
			log.Printf("warning: gboard auto-provisioning reported: %v", err)
		}
		defer gboard.ClosePfImeDaemon()
		screenW, screenH = detectScreenSize(*widthFlag, *heightFlag)
		model = readAndroidProp("ro.product.model", model)
		androidVer = readAndroidProp("ro.build.version.release", androidVer)
	}

	if !isDry && *usbNetRelay != "" {
		bridge, bErr := usbnet.StartUsbEthernetBridge(*usbNetRelay)
		if bErr != nil {
			log.Printf("warning: failed to start USB Ethernet internet bridge (%s): %v", *usbNetRelay, bErr)
		} else {
			log.Printf("USB Ethernet internet bridge (eth9 TRANSPORT_ETHERNET, Wi-Fi OFF) active -> %s", *usbNetRelay)
			defer func() { _ = bridge.Close() }()
		}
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
		err := runSession(*serverURL, *deviceID, *token, model, androidVer, screenW, screenH, kernelTouch, *dryRunSink, *usbNetRelay != "")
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

type wsReadResult struct {
	op  byte
	msg []byte
	err error
}

func runSession(
	serverURL, deviceID, token, model, androidVer string,
	screenW, screenH int,
	kernelTouch *uinput.KernelTouchDevice,
	dryRunSink string,
	hasUsbNet bool,
) error {
	ws, err := pfdp.DialWebSocket(serverURL, token, 10*time.Second)
	if err != nil {
		return err
	}
	defer func() { _ = ws.Close() }()

	caps := []string{
		"uinput_native",
		"uinput_touch",
		"gboard_uinput_tap",
		"ui_hierarchy",
		"jpeg_stream",
		"png_stream",
		"utf8_input",
		"app_lifecycle",
	}
	if hasUsbNet {
		caps = append(caps, "usb_ethernet_tunnel")
	}

	hello := pfdp.DeviceHelloPayload{
		Model:          model,
		AndroidVersion: androidVer,
		Screen:         pfdp.ScreenInfo{Width: screenW, Height: screenH, DensityDpi: 420},
		Capabilities:   caps,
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

	isDry := dryRunSink != ""
	if frame, _, fErr := captureLiveFrame(screenW, screenH, isDry); fErr == nil {
		_ = ws.SendBinary(frame)
	}

	stopStream := make(chan struct{})
	defer close(stopStream)
	if !isDry {
		go func() {
			const targetPeriod = 54 * time.Millisecond
			for {
				select {
				case <-stopStream:
					return
				default:
				}
				tStart := time.Now()
				frame, usedJpeg, fErr := captureLiveFrame(screenW, screenH, false)
				if fErr == nil {
					if sErr := ws.SendBinary(frame); sErr != nil {
						return
					}
				}
				elapsed := time.Since(tStart)
				wait := targetPeriod - elapsed
				if !usedJpeg {
					wait = 420 * time.Millisecond
				} else if wait < 10*time.Millisecond {
					wait = 10 * time.Millisecond
				}
				timer := time.NewTimer(wait)
				select {
				case <-stopStream:
					timer.Stop()
					return
				case <-timer.C:
				}
			}
		}()
	}

	readCh := make(chan wsReadResult, 32)
	go func() {
		for {
			op, msg, rErr := ws.ReadMessage()
			readCh <- wsReadResult{op: op, msg: msg, err: rErr}
			if rErr != nil {
				return
			}
		}
	}()

	locator := &gboard.LiveDeviceLocator{ScreenW: screenW, ScreenH: screenH}
	dryHolder := gboard.Rect{
		Left:   0,
		Top:    int(float64(screenH) * 0.602),
		Right:  screenW,
		Bottom: int(float64(screenH) * 0.939),
	}

	var trackingSeq int32 = 200
	for {
		res := <-readCh
		if res.err != nil {
			return res.err
		}
		if res.op != 0x01 {
			continue
		}
		t0 := time.Now()
		var env pfdp.Envelope
		if err := json.Unmarshal(res.msg, &env); err != nil {
			continue
		}

		var cmdErr error
		var ackHierarchy *screenHierarchyJSON
		var ackPkgInstalled *bool

		injectGboardGesture := func(points []uinput.TouchPoint, fb gboard.TouchFeedbackEvent) error {
			_ = sendTouchFeedback(ws, deviceID, fb)
			if isDry {
				return writeDryRunTrajectory(dryRunSink, points, screenW, screenH, &trackingSeq)
			}
			if kernelTouch == nil {
				return fmt.Errorf("/dev/uinput kernel touch device is not initialized")
			}
			return kernelTouch.InjectTrajectory(points)
		}

		switch env.Type {
		case "command.screen.request_hierarchy":
			ackHierarchy, cmdErr = dumpLiveHierarchy(isDry)

		case "command.input.touch_path":
			var cmd touchPathCmd
			if err := json.Unmarshal(env.Payload, &cmd); err != nil {
				cmdErr = err
			} else if !isDry && kernelTouch != nil {
				cmdErr = kernelTouch.InjectTrajectory(cmd.Points)
			} else if isDry {
				cmdErr = writeDryRunTrajectory(dryRunSink, cmd.Points, screenW, screenH, &trackingSeq)
			}

		case "command.app.launch":
			var cmd appLaunchCmd
			if err := json.Unmarshal(env.Payload, &cmd); err == nil && !isDry {
				_ = exec.Command("input", "keyevent", "KEYCODE_WAKEUP").Run()
				_ = exec.Command("wm", "dismiss-keyguard").Run()
				if strings.HasPrefix(cmd.ScreenHint, "http://") || strings.HasPrefix(cmd.ScreenHint, "https://") {
					args := []string{"start", "-a", "android.intent.action.VIEW", "-d", cmd.ScreenHint}
					if cmd.Package != "" {
						args = append(args, "-p", cmd.Package)
					}
					cmdErr = exec.Command("am", args...).Run()
				} else if cmd.Package == "com.android.settings" && cmd.ScreenHint == "accounts_add_google" {
					cmdErr = exec.Command("am", "start", "-a", "android.settings.ADD_ACCOUNT_SETTINGS").Run()
				} else if cmd.Package == "com.android.settings" {
					cmdErr = exec.Command("am", "start", "-a", "android.settings.SETTINGS").Run()
				} else {
					cmdErr = launchPackageMainActivity(cmd.Package)
				}
			}

		case "command.app.stop":
			var cmd appStopCmd
			if err := json.Unmarshal(env.Payload, &cmd); err != nil {
				cmdErr = err
			} else if !isDry && cmd.Package != "" {
				if cmd.ClearData {
					cmdErr = exec.Command("pm", "clear", cmd.Package).Run()
				} else {
					cmdErr = exec.Command("am", "force-stop", cmd.Package).Run()
				}
			}

		case "command.app.check_installed":
			var cmd appCheckInstalledCmd
			if err := json.Unmarshal(env.Payload, &cmd); err != nil {
				cmdErr = err
			} else if isDry {
				val := true
				ackPkgInstalled = &val
			} else {
				out, pErr := exec.Command("pm", "path", cmd.Package).Output()
				val := pErr == nil && strings.Contains(string(out), "package:")
				ackPkgInstalled = &val
			}

		case "command.input.type_sequence":
			var cmd typeSeqCmd
			if err := json.Unmarshal(env.Payload, &cmd); err != nil {
				cmdErr = err
			} else if len(cmd.Keystrokes) > 0 {
				specs := toGboardKeystrokeSpecs(cmd.Keystrokes)
				if isDry {
					dryLang := gboard.LangEN
					dryPage := gboard.PagePrime
					dryShift := false
					dryInject := func(points []uinput.TouchPoint, fb gboard.TouchFeedbackEvent) error {
						switch fb.KeyLabel {
						case "Shift":
							dryShift = !dryShift
						case "?123":
							dryPage = gboard.PageSym1
							dryShift = false
						case `=\<`:
							dryPage = gboard.PageSym2
						case "ABC":
							dryPage = gboard.PagePrime
							dryShift = false
						case "🌐":
							if dryLang == gboard.LangEN {
								dryLang = gboard.LangRU
							} else {
								dryLang = gboard.LangEN
							}
							dryPage = gboard.PagePrime
							dryShift = false
						default:
							if dryPage == gboard.PagePrime && dryShift {
								dryShift = false
							}
						}
						return injectGboardGesture(points, fb)
					}
					typer := gboard.NewBiometricTyper(
						gboard.TyperConfig{FastMode: true},
						func() (*gboard.KeyboardSnapshot, error) {
							return gboard.BuildCalibratedSnapshot(dryHolder, dryLang, dryPage, dryShift), nil
						},
						dryInject,
					)
					cmdErr = typer.TypeSequence(specs)
				} else {
					firstCall := true
					typer := gboard.NewBiometricTyper(
						gboard.TyperConfig{
							SelectLanguageFromPickerFn: locator.SelectLanguageFromPicker,
						},
						func() (*gboard.KeyboardSnapshot, error) {
							if firstCall {
								firstCall = false
								return locator.WaitForOpenSnapshot(2400 * time.Millisecond)
							}
							return locator.SnapshotOnce()
						},
						injectGboardGesture,
					)
					cmdErr = typer.TypeSequence(specs)
				}
			}

		case "command.input.key_event":
			var cmd keyEventCmd
			if err := json.Unmarshal(env.Payload, &cmd); err != nil {
				cmdErr = err
			} else if cmd.Key == "enter" || cmd.Key == "backspace" {
				role := gboard.RoleEnter
				if cmd.Key == "backspace" {
					role = gboard.RoleDelete
				}
				if isDry {
					typer := gboard.NewBiometricTyper(
						gboard.TyperConfig{FastMode: true},
						func() (*gboard.KeyboardSnapshot, error) {
							return gboard.BuildCalibratedSnapshot(dryHolder, gboard.LangEN, gboard.PagePrime, false), nil
						},
						injectGboardGesture,
					)
					cmdErr = typer.TapSpecialKey(role)
				} else {
					typer := gboard.NewBiometricTyper(
						gboard.TyperConfig{},
						locator.SnapshotOnce,
						injectGboardGesture,
					)
					if tapErr := typer.TapSpecialKey(role); tapErr != nil {
						code := androidKeycodeForSystemKey(cmd.Key)
						cmdErr = exec.Command("input", "keyevent", code).Run()
					}
				}
			} else if cmd.Key == "back" && !isDry {
				// On Android 17, physically tap Gboard's bottom-left `input_method_nav_back` (`⌄`)
				// via `/dev/uinput` when Gboard is open so Chrome never exits an external-intent tab!
				typer := gboard.NewBiometricTyper(
					gboard.TyperConfig{},
					locator.SnapshotOnce,
					injectGboardGesture,
				)
				if tapErr := typer.TapSpecialKey(gboard.RoleHideKeyboard); tapErr != nil {
					cmdErr = exec.Command("input", "keyevent", "KEYCODE_BACK").Run()
				}
			} else if !isDry {
				code := androidKeycodeForSystemKey(cmd.Key)
				cmdErr = exec.Command("input", "keyevent", code).Run()
			}

		case "command.device.reset_state":
			if !isDry {
				cmdErr = exec.Command("input", "keyevent", "KEYCODE_HOME").Run()
			}
		}

		dur := time.Since(t0).Milliseconds()
		if cmdErr != nil {
			_ = sendAck(ws, deviceID, env.MsgID, "error", cmdErr.Error(), dur, nil, nil)
		} else {
			_ = sendAck(ws, deviceID, env.MsgID, "ok", "", dur, ackHierarchy, ackPkgInstalled)
			if isDry && env.Type != "command.screen.request_hierarchy" && env.Type != "command.app.check_installed" {
				if frame, _, fErr := captureLiveFrame(screenW, screenH, true); fErr == nil {
					_ = ws.SendBinary(frame)
				}
			}
		}
	}
}
