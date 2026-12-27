package gboard

import (
	"bufio"
	"encoding/binary"
	"fmt"
	"io"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	gboardDePrefsPath = "/data/user_de/0/com.google.android.inputmethod.latin/shared_prefs/com.google.android.inputmethod.latin_preferences.xml"
	pfImeDexPath      = "/data/local/tmp/pf_ime.dex"
	pfImeDumpPath     = "/data/local/tmp/pf_ime_window_dump.xml"
)

var (
	insetsBottomRe = regexp.MustCompile(`mInsetsHint=Insets\{left=0,\s*top=0,\s*right=0,\s*bottom=(\d+)\}`)
	navBarBottomRe = regexp.MustCompile(`normal_mode_keyboard_bottom_gap_portrait"\s+value="(\d+)"`)
)

// ReadPfImeDaemonPacket reads one `[4-byte big-endian length][payload]` frame from `PfIme --daemon`.
func ReadPfImeDaemonPacket(r io.Reader) ([]byte, error) {
	var hdr [4]byte
	if _, err := io.ReadFull(r, hdr[:]); err != nil {
		return nil, err
	}
	n := binary.BigEndian.Uint32(hdr[:])
	if n == 0 {
		return []byte{}, nil
	}
	if n > 16*1024*1024 {
		return nil, fmt.Errorf("PfIme daemon packet size %d exceeds 16 MiB cap", n)
	}
	buf := make([]byte, n)
	if _, err := io.ReadFull(r, buf); err != nil {
		return nil, err
	}
	return buf, nil
}

type pfImeDaemonClient struct {
	mu     sync.Mutex
	cmd    *exec.Cmd
	stdin  io.WriteCloser
	stdout *bufio.Reader
}

var sharedPfImeDaemon pfImeDaemonClient

func (d *pfImeDaemonClient) stopLocked() {
	if d.stdin != nil {
		_ = d.stdin.Close()
		d.stdin = nil
	}
	if d.cmd != nil && d.cmd.Process != nil {
		_ = d.cmd.Process.Kill()
		_, _ = d.cmd.Process.Wait()
	}
	d.cmd = nil
	d.stdout = nil
}

func (d *pfImeDaemonClient) ensureStartedLocked() error {
	if d.cmd != nil && d.stdin != nil && d.stdout != nil {
		return nil
	}
	d.stopLocked()
	if _, err := os.Stat("/system/bin/app_process"); err != nil {
		return err
	}
	if _, err := os.Stat(pfImeDexPath); err != nil {
		return err
	}
	cmd := exec.Command("/system/bin/app_process", "/system/bin", "PfIme", "--daemon", pfImeDumpPath)
	cmd.Env = append(
		os.Environ(),
		"CLASSPATH=/system/framework/uiautomator.jar:"+pfImeDexPath,
		"ANDROID_DATA=/data/local/tmp",
	)
	if os.Geteuid() == 0 {
		cmd.SysProcAttr = &syscall.SysProcAttr{
			Credential: &syscall.Credential{Uid: 2000, Gid: 2000},
		}
	}
	stdinPipe, err := cmd.StdinPipe()
	if err != nil {
		return err
	}
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		_ = stdinPipe.Close()
		return err
	}
	if err := cmd.Start(); err != nil {
		_ = stdinPipe.Close()
		_ = stdoutPipe.Close()
		return err
	}
	d.cmd = cmd
	d.stdin = stdinPipe
	d.stdout = bufio.NewReaderSize(stdoutPipe, 128*1024)
	return nil
}

func (d *pfImeDaemonClient) requestLocked(op byte) ([]byte, error) {
	if err := d.ensureStartedLocked(); err != nil {
		return nil, err
	}
	if _, err := d.stdin.Write([]byte{op}); err != nil {
		d.stopLocked()
		return nil, err
	}
	pkt, err := ReadPfImeDaemonPacket(d.stdout)
	if err != nil {
		d.stopLocked()
		return nil, err
	}
	return pkt, nil
}

// ClosePfImeDaemon terminates the persistent `PfIme --daemon` subprocess if active.
func ClosePfImeDaemon() {
	sharedPfImeDaemon.mu.Lock()
	defer sharedPfImeDaemon.mu.Unlock()
	sharedPfImeDaemon.stopLocked()
}

// CaptureDaemonJpegFrame requests a fresh `540x1212` JPEG frame from `PfIme --daemon` (~15-22 FPS).
func CaptureDaemonJpegFrame() ([]byte, error) {
	sharedPfImeDaemon.mu.Lock()
	defer sharedPfImeDaemon.mu.Unlock()

	pkt, err := sharedPfImeDaemon.requestLocked('F')
	if err != nil {
		pkt, err = sharedPfImeDaemon.requestLocked('F')
		if err != nil {
			return nil, err
		}
	}
	if len(pkt) < 4 {
		return nil, fmt.Errorf("empty screenshot frame from PfIme daemon")
	}
	return pkt, nil
}

func requestDaemonWindowDump(outPath string) ([]byte, error) {
	sharedPfImeDaemon.mu.Lock()
	defer sharedPfImeDaemon.mu.Unlock()

	_ = os.Remove(pfImeDumpPath)
	if _, err := sharedPfImeDaemon.requestLocked('D'); err != nil {
		_ = os.Remove(pfImeDumpPath)
		if _, err2 := sharedPfImeDaemon.requestLocked('D'); err2 != nil {
			return nil, err2
		}
	}
	raw, err := os.ReadFile(pfImeDumpPath)
	if err != nil || len(raw) == 0 {
		return nil, fmt.Errorf("PfIme daemon dump file empty: %w", err)
	}
	if outPath != "" && outPath != pfImeDumpPath {
		_ = os.WriteFile(outPath, raw, 0o644)
	}
	return raw, nil
}

func upsertXmlTag(raw, tagKind, name, newElement string) string {
	reSelfClosing := regexp.MustCompile(fmt.Sprintf(`<%s\s+name="%s"[^>]*/>`, regexp.QuoteMeta(tagKind), regexp.QuoteMeta(name)))
	if reSelfClosing.MatchString(raw) {
		return reSelfClosing.ReplaceAllString(raw, newElement)
	}
	rePaired := regexp.MustCompile(fmt.Sprintf(`(?s)<%s\s+name="%s"[^>]*>.*?</%s>`, regexp.QuoteMeta(tagKind), regexp.QuoteMeta(name), regexp.QuoteMeta(tagKind)))
	if rePaired.MatchString(raw) {
		return rePaired.ReplaceAllString(raw, newElement)
	}
	closeIdx := strings.LastIndex(raw, "</map>")
	if closeIdx < 0 {
		return raw
	}
	return raw[:closeIdx] + "    " + newElement + "\n" + raw[closeIdx:]
}

// PatchGboardPreferencesXML ensures English (US) QWERTY + Russian (Russia) ЙЦУКЕН,
// dedicated `🌐` language switch key, key press popups, and deterministic typing settings.
func PatchGboardPreferencesXML(raw string) (string, bool) {
	if !strings.Contains(raw, "<map>") || !strings.Contains(raw, "</map>") {
		return raw, false
	}
	updated := raw

	if !strings.Contains(updated, "en-US:qwerty") || !strings.Contains(updated, "ru-RU:russian") {
		updated = upsertXmlTag(
			updated,
			"string",
			"enabled_input_method_entries",
			`<string name="enabled_input_method_entries">en-US:qwerty;ru-RU:russian</string>`,
		)
	}
	if !strings.Contains(updated, `name="enabled_ime_language_tags">en-US;ru<`) &&
		!strings.Contains(updated, `name="enabled_ime_language_tags">ru;en-US<`) {
		updated = upsertXmlTag(
			updated,
			"string",
			"enabled_ime_language_tags",
			`<string name="enabled_ime_language_tags">en-US;ru</string>`,
		)
	}
	updated = upsertXmlTag(
		updated,
		"int",
		"enable_reason_en-US_qwerty",
		`<int name="enable_reason_en-US_qwerty" value="1" />`,
	)
	updated = upsertXmlTag(
		updated,
		"int",
		"enable_reason_ru-RU_russian",
		`<int name="enable_reason_ru-RU_russian" value="2" />`,
	)
	updated = upsertXmlTag(
		updated,
		"boolean",
		"show_language_switch_key",
		`<boolean name="show_language_switch_key" value="true" />`,
	)
	updated = upsertXmlTag(
		updated,
		"boolean",
		"show_emoji_switch_key",
		`<boolean name="show_emoji_switch_key" value="false" />`,
	)
	updated = upsertXmlTag(
		updated,
		"boolean",
		"enable_popup_on_keypress",
		`<boolean name="enable_popup_on_keypress" value="true" />`,
	)
	updated = upsertXmlTag(
		updated,
		"boolean",
		"pref_key_auto_correction",
		`<boolean name="pref_key_auto_correction" value="false" />`,
	)
	updated = upsertXmlTag(
		updated,
		"boolean",
		"return_to_prime_after_apostrophe",
		`<boolean name="return_to_prime_after_apostrophe" value="false" />`,
	)

	return updated, updated != raw
}

// EnsureOnDeviceGboardReady enforces stealth `show_touches=0`, locks Portrait rotation (`rotation=0`),
// embeds `pf_ime.dex`, and ensures Gboard has EN + RU layouts, `🌐` key, and visual key popups active.
func EnsureOnDeviceGboardReady(pfImeDex []byte) error {
	ClosePfImeDaemon()

	// 1. Enforce natural stealth touch view (`show_touches=0`) and lock Portrait stand orientation (`1080x2424`).
	_ = exec.Command("settings", "put", "system", "show_touches", "0").Run()
	_ = exec.Command("settings", "put", "system", "accelerometer_rotation", "0").Run()
	_ = exec.Command("settings", "put", "system", "user_rotation", "0").Run()
	_ = exec.Command("wm", "user-rotation", "lock", "0").Run()
	_ = exec.Command("ime", "set", "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME").Run()

	// 2. Write embedded `pf_ime.dex` to `/data/local/tmp/pf_ime.dex` (world-readable for UID 2000 shell).
	if len(pfImeDex) >= 64 {
		if err := os.WriteFile(pfImeDexPath, pfImeDex, 0o644); err != nil {
			return fmt.Errorf("write %s: %w", pfImeDexPath, err)
		}
	}

	// 3. Verify and patch Gboard preferences XML if needed, preserving exact owner UID/GID and SELinux label.
	st, err := os.Stat(gboardDePrefsPath)
	if err != nil {
		return nil
	}
	rawBytes, err := os.ReadFile(gboardDePrefsPath)
	if err != nil {
		return nil
	}
	patched, changed := PatchGboardPreferencesXML(string(rawBytes))
	if !changed {
		return nil
	}

	if err := os.WriteFile(gboardDePrefsPath, []byte(patched), st.Mode().Perm()); err != nil {
		return fmt.Errorf("patch gboard prefs: %w", err)
	}
	if sysStat, ok := st.Sys().(*syscall.Stat_t); ok {
		_ = os.Chown(gboardDePrefsPath, int(sysStat.Uid), int(sysStat.Gid))
	}
	_ = exec.Command("restorecon", gboardDePrefsPath).Run()
	_ = exec.Command("am", "force-stop", GboardPackage).Run()
	return nil
}

func runPfImeDumpToFile(outPath string) ([]byte, error) {
	_ = os.Remove(outPath)
	cmd := exec.Command("/system/bin/app_process", "/system/bin", "PfIme", outPath)
	cmd.Env = append(
		os.Environ(),
		"CLASSPATH=/system/framework/uiautomator.jar:"+pfImeDexPath,
		"ANDROID_DATA=/data/local/tmp",
	)
	if os.Geteuid() == 0 {
		cmd.SysProcAttr = &syscall.SysProcAttr{
			Credential: &syscall.Credential{Uid: 2000, Gid: 2000},
		}
	}
	out, err := cmd.CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("PfIme failed: %w (%s)", err, strings.TrimSpace(string(out)))
	}
	return os.ReadFile(outPath)
}

func runUiAutomatorWindowsDumpToFile(outPath string) ([]byte, error) {
	_ = os.Remove(outPath)
	if err := exec.Command("uiautomator", "dump", "--windows", outPath).Run(); err != nil {
		return nil, err
	}
	return os.ReadFile(outPath)
}

// DumpInteractiveWindowsXML reads all interactive AccessibilityWindowInfo trees via persistent
// `PfIme --daemon` (`'D'`), falling back to single-shot `PfIme` and `uiautomator dump --windows`.
func DumpInteractiveWindowsXML(outPath string) ([]byte, error) {
	if outPath == "" {
		outPath = pfImeDumpPath
	}
	if raw, err := requestDaemonWindowDump(outPath); err == nil && len(raw) > 0 {
		return raw, nil
	}
	if raw, err := runPfImeDumpToFile(outPath); err == nil && len(raw) > 0 {
		return raw, nil
	}
	return runUiAutomatorWindowsDumpToFile(outPath)
}

// LiveDeviceLocator reads open Gboard key coordinates via `PfIme --daemon` -> `uiautomator dump --windows`
// -> calibrated geometric fallback on `InputMethod` window bounds.
type LiveDeviceLocator struct {
	ScreenW int
	ScreenH int
}

func (l *LiveDeviceLocator) detectOpenImeFallbackHolder() (Rect, bool) {
	imeOut, err := exec.Command("dumpsys", "input_method").Output()
	if err != nil {
		return Rect{}, false
	}
	imeStr := string(imeOut)
	if !strings.Contains(imeStr, "mInputShown=true") && !strings.Contains(imeStr, "mIsInputViewShown=true") {
		return Rect{}, false
	}

	screenW := l.ScreenW
	screenH := l.ScreenH
	if screenW <= 0 {
		screenW = 1080
	}
	if screenH <= 0 {
		screenH = 2424
	}

	bottomGap := int(float64(screenH) * 0.061)
	if rawPrefs, pErr := os.ReadFile(gboardDePrefsPath); pErr == nil {
		if m := navBarBottomRe.FindStringSubmatch(string(rawPrefs)); len(m) == 2 {
			if gap, gErr := strconv.Atoi(m[1]); gErr == nil && gap > 0 && gap < 300 {
				bottomGap = gap + 22
			}
		}
	}

	imeHeight := int(float64(screenH) * 0.398)
	if winOut, wErr := exec.Command("dumpsys", "window", "windows").Output(); wErr == nil {
		if m := insetsBottomRe.FindStringSubmatch(string(winOut)); len(m) == 2 {
			if h, hErr := strconv.Atoi(m[1]); hErr == nil && h > 400 && h < screenH {
				imeHeight = h
			}
		}
	}

	top := screenH - imeHeight
	bottom := screenH - bottomGap
	if bottom-top < 400 {
		top = int(float64(screenH) * 0.602)
		bottom = int(float64(screenH) * 0.939)
	}
	return Rect{Left: 0, Top: top, Right: screenW, Bottom: bottom}, true
}

// SnapshotOnce reads the currently visible Gboard layout once without waiting.
func (l *LiveDeviceLocator) SnapshotOnce() (*KeyboardSnapshot, error) {
	if raw, err := DumpInteractiveWindowsXML(pfImeDumpPath); err == nil && len(raw) > 0 {
		if snap, pErr := ParseWindowDumpXML(raw); pErr == nil {
			return snap, nil
		}
	}
	if holder, open := l.detectOpenImeFallbackHolder(); open {
		lang := LangEN
		if rawPrefs, err := os.ReadFile(gboardDePrefsPath); err == nil {
			if strings.Contains(string(rawPrefs), `current_input_method_entry">ru`) {
				lang = LangRU
			}
		}
		return BuildCalibratedSnapshot(holder, lang, PagePrime, false), nil
	}
	return nil, fmt.Errorf("gboard soft keyboard is not currently visible on screen")
}

// SelectLanguageFromPicker locates the target language option inside Android's picker dialog
// opened after tapping IME switcher or long-pressing Gboard's Spacebar on URI/Email fields without `🌐`.
func (l *LiveDeviceLocator) SelectLanguageFromPicker(target Lang) (Rect, bool) {
	deadline := time.Now().Add(950 * time.Millisecond)
	for {
		if raw, err := DumpInteractiveWindowsXML(pfImeDumpPath); err == nil && len(raw) > 0 {
			if rect, ok := FindLanguagePickerOptionBounds(raw, target); ok {
				return rect, true
			}
		}
		if time.Now().After(deadline) {
			break
		}
		time.Sleep(130 * time.Millisecond)
	}
	return Rect{}, false
}

// WaitForOpenSnapshot polls up to `timeout` for Gboard to finish sliding open after an input field tap.
func (l *LiveDeviceLocator) WaitForOpenSnapshot(timeout time.Duration) (*KeyboardSnapshot, error) {
	deadline := time.Now().Add(timeout)
	var lastErr error
	for {
		snap, err := l.SnapshotOnce()
		if err == nil {
			return snap, nil
		}
		lastErr = err
		if time.Now().After(deadline) {
			break
		}
		time.Sleep(120 * time.Millisecond)
	}
	return nil, lastErr
}
