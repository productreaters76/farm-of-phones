package main

import (
	"bytes"
	"encoding/binary"
	"os"
	"strings"
	"testing"

	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/pfdp"
)

func TestAndroidKeycodeForSystemKey(t *testing.T) {
	cases := map[string]string{
		"back":      "KEYCODE_BACK",
		"enter":     "KEYCODE_ENTER",
		"home":      "KEYCODE_HOME",
		"backspace": "KEYCODE_DEL",
	}
	for k, want := range cases {
		if got := androidKeycodeForSystemKey(k); got != want {
			t.Fatalf("androidKeycodeForSystemKey(%q) = %q, want %q", k, got, want)
		}
	}
}

func TestParseResolvedActivityComponent(t *testing.T) {
	raw := "priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=false\norg.fossify.notes/.activities.SplashActivity.Green\n"
	got := parseResolvedActivityComponent(raw)
	want := "org.fossify.notes/.activities.SplashActivity.Green"
	if got != want {
		t.Fatalf("parseResolvedActivityComponent() = %q, want %q", got, want)
	}
	if empty := parseResolvedActivityComponent("No activity found\n"); empty != "" {
		t.Fatalf("expected empty component, got %q", empty)
	}
}

func TestEmbeddedPfImeDexHeaderValidAndStrictNoInputTextOrClipboard(t *testing.T) {
	if len(embeddedPfImeDex) < 112 {
		t.Fatalf("embedded pf_ime.dex too short: %d", len(embeddedPfImeDex))
	}
	if !bytes.HasPrefix(embeddedPfImeDex, []byte("dex\n035\x00")) {
		t.Fatalf("embedded pf_ime.dex missing dex 035 magic")
	}

	srcBytes, err := os.ReadFile("main.go")
	if err != nil {
		t.Fatalf("read main.go: %v", err)
	}
	src := string(srcBytes)
	if strings.Contains(src, `"input", "text"`) {
		t.Fatalf("strict /dev/uinput policy violated: main.go must NOT contain exec.Command(\"input\", \"text\", ...)")
	}
	if strings.Contains(src, `"279"`) || strings.Contains(src, "KEYCODE_PASTE") || strings.Contains(src, "pf_clip.dex") {
		t.Fatalf("strict /dev/uinput policy violated: main.go must NOT use clipboard paste / pf_clip.dex")
	}
}

func TestToGboardKeystrokeSpecsConversion(t *testing.T) {
	specs := toGboardKeystrokeSpecs([]keystrokeItem{
		{Char: "П", DelayBeforeMs: 85, HoldMs: 54},
		{Char: "!", DelayBeforeMs: 92, HoldMs: 48},
	})
	if len(specs) != 2 || specs[0].Char != "П" || specs[1].Char != "!" {
		t.Fatalf("unexpected specs: %+v", specs)
	}
}

func TestParseUiAutomatorXML(t *testing.T) {
	sample := `<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" package="com.android.settings" content-desc="" clickable="false" enabled="true" focused="false" bounds="[0,0][1080,2424]">
    <node index="1" text="Search settings" resource-id="com.android.settings:id/search_action_bar_title" class="android.widget.EditText" package="com.android.settings" content-desc="Search" clickable="true" enabled="true" focused="true" bounds="[120,180][960,310]" />
  </node>
</hierarchy>`

	h, err := parseUiAutomatorXML([]byte(sample))
	if err != nil {
		t.Fatalf("parseUiAutomatorXML unexpected error: %v", err)
	}
	if h.PackageName != "com.android.settings" {
		t.Fatalf("PackageName = %q, want com.android.settings", h.PackageName)
	}
	if len(h.Nodes) != 2 {
		t.Fatalf("len(Nodes) = %d, want 2", len(h.Nodes))
	}
	n := h.Nodes[1]
	if n.Text != "Search settings" || !n.Clickable || !n.Editable || !n.Focused {
		t.Fatalf("unexpected node attributes: %+v", n)
	}
	if n.Bounds.Left != 120 || n.Bounds.Top != 180 || n.Bounds.Right != 960 || n.Bounds.Bottom != 310 {
		t.Fatalf("unexpected bounds: %+v", n.Bounds)
	}
}

func TestParseUiAutomatorXML_MultiWindowPrefersForegroundPackageAndFiltersGboardKeys(t *testing.T) {
	multiWin := `<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="9:30" class="android.widget.TextView" package="com.android.systemui" content-desc="" clickable="false" bounds="[40,20][140,80]" />
  <node index="1" text="" class="android.widget.FrameLayout" package="com.android.chrome" content-desc="Web View" clickable="false" bounds="[0,152][1080,2424]" />
  <node index="2" text=" Logout" class="android.widget.TextView" package="com.android.chrome" content-desc="Logout" clickable="true" bounds="[520,380][680,450]" />
  <node index="3" text="q" class="android.widget.FrameLayout" package="com.google.android.inputmethod.latin" content-desc="q" clickable="true" bounds="[10,1610][115,1760]" />
</hierarchy>`

	h, err := parseUiAutomatorXML([]byte(multiWin))
	if err != nil {
		t.Fatalf("parseUiAutomatorXML error: %v", err)
	}
	if h.PackageName != "com.android.chrome" {
		t.Fatalf("PackageName = %q, want com.android.chrome", h.PackageName)
	}
	for _, n := range h.Nodes {
		if n.Text == "q" {
			t.Fatalf("Gboard key node leaked into foreground UI hierarchy: %+v", n)
		}
	}
}

func TestHierarchyNeedsMultiWindowFallback_AllLocales(t *testing.T) {
	if !needsMultiWindowFallback(nil) {
		t.Fatalf("nil hierarchy must require multi-window fallback")
	}
	shellOnly := &screenHierarchyJSON{
		PackageName: "com.android.chrome",
		Nodes: []uiNodeJSON{
			{ClassName: "android.widget.FrameLayout", ContentDesc: "Web View"},
			{ClassName: "android.widget.EditText", Text: "automationexercise.com"},
		},
	}
	if !needsMultiWindowFallback(shellOnly) {
		t.Fatalf("unpopulated English Chrome WebView shell must require multi-window fallback")
	}

	russianChromeShell := &screenHierarchyJSON{
		PackageName: "com.android.chrome",
		Nodes: []uiNodeJSON{
			{
				ClassName:   "android.widget.FrameLayout",
				ResourceID:  "com.android.chrome:id/compositor_view_holder",
				ContentDesc: "Веб-просмотр",
			},
			{
				ClassName:  "android.widget.EditText",
				ResourceID: "com.android.chrome:id/url_bar",
				Text:       "google.com/recaptcha/api2/demo",
			},
		},
	}
	if !needsMultiWindowFallback(russianChromeShell) {
		t.Fatalf("unpopulated Russian Chrome WebView shell ('Веб-просмотр') must require multi-window fallback")
	}

	populated := &screenHierarchyJSON{
		PackageName: "com.android.chrome",
		Nodes:       make([]uiNodeJSON, 40),
	}
	populated.Nodes[0] = uiNodeJSON{ClassName: "android.widget.FrameLayout", ContentDesc: "Web View"}
	if needsMultiWindowFallback(populated) {
		t.Fatalf("populated Chrome WebView (40 nodes) must not trigger fallback")
	}
}

func TestEncodePfvfJpegFrameHeader(t *testing.T) {
	jpg := []byte{0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0xff, 0xd9}
	frame, err := pfdp.EncodePfvfFrame(pfdp.CodecJPEG, 1080, 2424, 1735000000123, jpg)
	if err != nil {
		t.Fatalf("EncodePfvfFrame(CodecJPEG) error: %v", err)
	}
	if string(frame[0:4]) != "PFVF" {
		t.Fatalf("missing PFVF magic")
	}
	if frame[4] != pfdp.CodecJPEG {
		t.Fatalf("codec byte = 0x%02x, want CodecJPEG (0x01)", frame[4])
	}
	if gotW := binary.BigEndian.Uint16(frame[5:7]); gotW != 1080 {
		t.Fatalf("logical width = %d, want 1080", gotW)
	}
	if gotH := binary.BigEndian.Uint16(frame[7:9]); gotH != 2424 {
		t.Fatalf("logical height = %d, want 2424", gotH)
	}
	if !bytes.Equal(frame[17:], jpg) {
		t.Fatalf("JPEG payload mismatch")
	}
}
