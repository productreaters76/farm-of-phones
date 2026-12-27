package gboard

import (
	"bytes"
	"encoding/binary"
	"math"
	"strings"
	"testing"

	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/uinput"
)

const sampleEnLowerXML = `<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" resource-id="com.google.android.inputmethod.latin:id/keyboard_holder" package="com.google.android.inputmethod.latin" clickable="false" bounds="[0,1459][1080,2276]">
    <node index="1" resource-id="com.google.android.inputmethod.latin:id/D01" package="com.google.android.inputmethod.latin" content-desc="q" clickable="true" selected="false" bounds="[5,1607][112,1774]">
      <node index="0" resource-id="com.google.android.inputmethod.latin:id/0_resource_name_obfuscated" package="com.google.android.inputmethod.latin" text="1" content-desc="" clickable="false" bounds="[88,1607][105,1650]" />
    </node>
    <node index="2" resource-id="com.google.android.inputmethod.latin:id/D02" package="com.google.android.inputmethod.latin" content-desc="w" clickable="true" selected="false" bounds="[112,1607][219,1774]" />
    <node index="3" resource-id="com.google.android.inputmethod.latin:id/C01" package="com.google.android.inputmethod.latin" content-desc="a" clickable="true" selected="false" bounds="[5,1774][165,1941]" />
    <node index="4" resource-id="com.google.android.inputmethod.latin:id/key_pos_shift" package="com.google.android.inputmethod.latin" content-desc="Shift" clickable="true" selected="false" bounds="[5,1941][165,2108]" />
    <node index="5" resource-id="com.google.android.inputmethod.latin:id/key_pos_del" package="com.google.android.inputmethod.latin" content-desc="Delete" clickable="true" selected="false" bounds="[914,1941][1075,2108]" />
    <node index="6" resource-id="com.google.android.inputmethod.latin:id/key_pos_switch_to_symbol" package="com.google.android.inputmethod.latin" content-desc="Symbol keyboard" clickable="true" selected="false" bounds="[5,2108][165,2276]" />
    <node index="7" resource-id="com.google.android.inputmethod.latin:id/A02" package="com.google.android.inputmethod.latin" content-desc="," clickable="true" selected="false" bounds="[165,2108][272,2276]" />
    <node index="8" resource-id="com.google.android.inputmethod.latin:id/key_pos_switch_to_next_language" package="com.google.android.inputmethod.latin" content-desc="Next language" clickable="true" selected="false" bounds="[272,2108][379,2276]" />
    <node index="9" resource-id="com.google.android.inputmethod.latin:id/key_pos_space" package="com.google.android.inputmethod.latin" content-desc="Space" clickable="true" selected="false" bounds="[379,2108][807,2276]" />
    <node index="10" resource-id="com.google.android.inputmethod.latin:id/A08" package="com.google.android.inputmethod.latin" content-desc="." clickable="true" selected="false" bounds="[807,2108][914,2276]" />
    <node index="11" resource-id="com.google.android.inputmethod.latin:id/key_pos_ime_action" package="com.google.android.inputmethod.latin" content-desc="Enter" clickable="true" selected="false" bounds="[914,2108][1075,2276]" />
  </node>
</hierarchy>`

const sampleRuUpperXML = `<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" resource-id="com.google.android.inputmethod.latin:id/keyboard_holder" package="com.google.android.inputmethod.latin" clickable="false" bounds="[0,1459][1080,2276]">
    <node index="1" resource-id="com.google.android.inputmethod.latin:id/D01" package="com.google.android.inputmethod.latin" content-desc="Й" clickable="true" selected="false" bounds="[6,1607][103,1774]" />
    <node index="2" resource-id="com.google.android.inputmethod.latin:id/D05" package="com.google.android.inputmethod.latin" content-desc="Е" clickable="true" selected="false" bounds="[394,1607][491,1774]" />
    <node index="3" resource-id="com.google.android.inputmethod.latin:id/B07" package="com.google.android.inputmethod.latin" content-desc="Ь" clickable="true" selected="false" bounds="[677,1941][769,2108]" />
    <node index="4" resource-id="com.google.android.inputmethod.latin:id/key_pos_shift" package="com.google.android.inputmethod.latin" content-desc="Shift enabled" clickable="true" selected="false" bounds="[6,1941][125,2108]" />
    <node index="5" resource-id="com.google.android.inputmethod.latin:id/key_pos_del" package="com.google.android.inputmethod.latin" content-desc="Удалить" clickable="true" selected="false" bounds="[954,1941][1074,2108]" />
    <node index="6" resource-id="com.google.android.inputmethod.latin:id/key_pos_switch_to_symbol" package="com.google.android.inputmethod.latin" content-desc="Клавиатура символов" clickable="true" selected="false" bounds="[5,2108][165,2276]" />
    <node index="7" resource-id="com.google.android.inputmethod.latin:id/key_pos_switch_to_next_language" package="com.google.android.inputmethod.latin" content-desc="Следующий язык" clickable="true" selected="false" bounds="[272,2108][379,2276]" />
    <node index="8" resource-id="com.google.android.inputmethod.latin:id/key_pos_space" package="com.google.android.inputmethod.latin" content-desc="Пробел" clickable="true" selected="false" bounds="[379,2108][807,2276]" />
    <node index="9" resource-id="com.google.android.inputmethod.latin:id/key_pos_ime_action" package="com.google.android.inputmethod.latin" content-desc="Ввод" clickable="true" selected="false" bounds="[914,2108][1075,2276]" />
  </node>
</hierarchy>`

const sampleRuSym1XML = `<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" resource-id="com.google.android.inputmethod.latin:id/keyboard_holder" package="com.google.android.inputmethod.latin" clickable="false" bounds="[0,1459][1080,2276]">
    <node index="1" resource-id="com.google.android.inputmethod.latin:id/D01" package="com.google.android.inputmethod.latin" content-desc="1" clickable="true" bounds="[5,1607][112,1774]" />
    <node index="2" resource-id="com.google.android.inputmethod.latin:id/C01" package="com.google.android.inputmethod.latin" content-desc="@" clickable="true" bounds="[5,1774][112,1941]" />
    <node index="3" resource-id="com.google.android.inputmethod.latin:id/C02" package="com.google.android.inputmethod.latin" content-desc="#" clickable="true" bounds="[112,1774][219,1941]" />
    <node index="4" resource-id="com.google.android.inputmethod.latin:id/C03" package="com.google.android.inputmethod.latin" content-desc="Ruble" clickable="true" bounds="[219,1774][326,1941]" />
    <node index="5" resource-id="com.google.android.inputmethod.latin:id/C04" package="com.google.android.inputmethod.latin" content-desc="Нижнее подчеркивание" clickable="true" bounds="[326,1774][433,1941]" />
    <node index="6" resource-id="com.google.android.inputmethod.latin:id/C06" package="com.google.android.inputmethod.latin" content-desc="Дефис" clickable="true" bounds="[540,1774][647,1941]" />
    <node index="7" resource-id="com.google.android.inputmethod.latin:id/B06" package="com.google.android.inputmethod.latin" content-desc="Восклицательный знак" clickable="true" bounds="[700,1941][807,2108]" />
    <node index="8" resource-id="com.google.android.inputmethod.latin:id/B07" package="com.google.android.inputmethod.latin" content-desc="Вопросительный знак" clickable="true" bounds="[807,1941][914,2108]" />
    <node index="9" resource-id="com.google.android.inputmethod.latin:id/key_pos_shift" package="com.google.android.inputmethod.latin" content-desc="Дополнительные символы" clickable="true" bounds="[5,1941][165,2108]" />
    <node index="10" resource-id="com.google.android.inputmethod.latin:id/key_pos_back_to_prime" package="com.google.android.inputmethod.latin" content-desc="Буквенная клавиатура" clickable="true" bounds="[5,2108][165,2276]" />
  </node>
</hierarchy>`

func TestParseWindowDumpXML_EnglishRussianAndSymbols(t *testing.T) {
	enSnap, err := ParseWindowDumpXML([]byte(sampleEnLowerXML))
	if err != nil {
		t.Fatalf("ParseWindowDumpXML(en): %v", err)
	}
	if enSnap.Lang != LangEN || enSnap.Page != PagePrime || enSnap.ShiftActive {
		t.Fatalf("unexpected EN state: lang=%s page=%s shift=%v", enSnap.Lang, enSnap.Page, enSnap.ShiftActive)
	}
	if _, hasDigitHint := enSnap.DirectKeys['1']; hasDigitHint {
		t.Fatalf("non-clickable superscript '1' hint on 'q' must NOT be indexed as clickable '1' key")
	}
	if r, ok := enSnap.LetterKeys['q']; !ok || r.Left != 5 || r.Right != 112 {
		t.Fatalf("missing or wrong 'q' bounds: %+v (ok=%v)", r, ok)
	}
	if _, ok := enSnap.RoleKeys[RoleNextLanguage]; !ok {
		t.Fatalf("expected RoleNextLanguage on EN keyboard")
	}

	ruSnap, err := ParseWindowDumpXML([]byte(sampleRuUpperXML))
	if err != nil {
		t.Fatalf("ParseWindowDumpXML(ru): %v", err)
	}
	if ruSnap.Lang != LangRU || ruSnap.Page != PagePrime || !ruSnap.ShiftActive {
		t.Fatalf("unexpected RU upper state: lang=%s page=%s shift=%v", ruSnap.Lang, ruSnap.Page, ruSnap.ShiftActive)
	}
	if _, ok := ruSnap.LetterKeys['й']; !ok {
		t.Fatalf("expected lowercase-normalized 'й' in LetterKeys")
	}

	symSnap, err := ParseWindowDumpXML([]byte(sampleRuSym1XML))
	if err != nil {
		t.Fatalf("ParseWindowDumpXML(sym1): %v", err)
	}
	if symSnap.Page != PageSym1 {
		t.Fatalf("expected PageSym1, got %s", symSnap.Page)
	}
	for _, ch := range []rune{'1', '@', '#', '₽', '_', '-', '!', '?'} {
		if _, ok := symSnap.DirectKeys[ch]; !ok {
			t.Fatalf("expected symbol %q in RU_SYM_1 DirectKeys", string(ch))
		}
	}
	if _, ok := symSnap.RoleKeys[RoleMoreSymbols]; !ok {
		t.Fatalf("expected RoleMoreSymbols on SYM_1")
	}
	if _, ok := symSnap.RoleKeys[RoleBackToPrime]; !ok {
		t.Fatalf("expected RoleBackToPrime on SYM_1")
	}
}

func TestCalibratedFallbackLayout_CoversAllPagesAndBounds(t *testing.T) {
	holder := Rect{Left: 0, Top: 1459, Right: 1080, Bottom: 2276}
	for _, lang := range []Lang{LangEN, LangRU} {
		for _, page := range []Page{PagePrime, PageSym1, PageSym2} {
			snap := BuildCalibratedSnapshot(holder, lang, page, false)
			if snap.Holder != holder {
				t.Fatalf("holder mismatch: %+v", snap.Holder)
			}
			for role, b := range snap.RoleKeys {
				if b.Width() < 40 || b.Height() < 60 || !holder.ContainsRect(b) {
					t.Fatalf("invalid role %s bounds %+v for %s/%s", role, b, lang, page)
				}
			}
		}
	}
}

type simulatedGboardEnv struct {
	holder       Rect
	lang         Lang
	page         Page
	shiftActive  bool
	hideGlobeUri bool
	pickerOpen   bool
	typed        strings.Builder
	gestures     [][]uinput.TouchPoint
	feedbacks    []TouchFeedbackEvent
}

func newSimulatedGboardEnv(initialLang Lang, initialShift bool) *simulatedGboardEnv {
	return &simulatedGboardEnv{
		holder:      Rect{Left: 0, Top: 1459, Right: 1080, Bottom: 2276},
		lang:        initialLang,
		page:        PagePrime,
		shiftActive: initialShift,
	}
}

func (e *simulatedGboardEnv) Snapshot() (*KeyboardSnapshot, error) {
	snap := BuildCalibratedSnapshot(e.holder, e.lang, e.page, e.shiftActive)
	if e.hideGlobeUri {
		snap.FromLiveDump = true
		if globeBox, ok := snap.RoleKeys[RoleNextLanguage]; ok {
			delete(snap.RoleKeys, RoleNextLanguage)
			snap.DirectKeys['/'] = globeBox
		}
	}
	return snap, nil
}

func (e *simulatedGboardEnv) Inject(points []uinput.TouchPoint, fb TouchFeedbackEvent) error {
	e.gestures = append(e.gestures, points)
	e.feedbacks = append(e.feedbacks, fb)

	start := points[0]
	end := points[len(points)-1]
	durMs := end.TOffsetMs - start.TOffsetMs

	if fb.TargetBounds != nil {
		if start.X < float64(fb.TargetBounds.Left) || start.X > float64(fb.TargetBounds.Right) ||
			start.Y < float64(fb.TargetBounds.Top) || start.Y > float64(fb.TargetBounds.Bottom) {
			return errPointOutsideTarget(start, *fb.TargetBounds)
		}
	}

	// Simulate Android's "Change keyboard" dialog opened via Spacebar long-press
	if e.pickerOpen {
		enRow := Rect{Left: 120, Top: 980, Right: 960, Bottom: 1110}
		ruRow := Rect{Left: 120, Top: 1120, Right: 960, Bottom: 1250}
		if enRow.Contains(start.X, start.Y) {
			e.lang = LangEN
			e.shiftActive = false
			e.pickerOpen = false
			return nil
		}
		if ruRow.Contains(start.X, start.Y) {
			e.lang = LangRU
			e.shiftActive = false
			e.pickerOpen = false
			return nil
		}
	}

	snap, _ := e.Snapshot()

	for role, rect := range snap.RoleKeys {
		if rect.Contains(start.X, start.Y) {
			switch role {
			case RoleShift:
				e.shiftActive = !e.shiftActive
			case RoleSymbol:
				e.page = PageSym1
				e.shiftActive = false
			case RoleMoreSymbols:
				if e.page == PageSym1 {
					e.page = PageSym2
				} else {
					e.page = PageSym1
				}
			case RoleBackToPrime:
				e.page = PagePrime
				e.shiftActive = false
			case RoleNextLanguage:
				if e.lang == LangEN {
					e.lang = LangRU
				} else {
					e.lang = LangEN
				}
				e.page = PagePrime
				e.shiftActive = false
			case RoleSpace:
				if durMs >= 400 {
					e.pickerOpen = true
				} else {
					e.typed.WriteRune(' ')
					if e.page != PagePrime {
						e.page = PagePrime
					}
				}
			case RoleEnter:
				e.typed.WriteRune('\n')
			case RoleDelete:
				cur := []rune(e.typed.String())
				if len(cur) > 0 {
					e.typed.Reset()
					e.typed.WriteString(string(cur[:len(cur)-1]))
				}
			}
			return nil
		}
	}

	if e.page == PagePrime {
		for ch, rect := range snap.LetterKeys {
			if rect.Contains(start.X, start.Y) {
				out := ch
				if durMs >= 350 {
					if ch == 'ь' {
						out = 'ъ'
					} else if ch == 'е' && (end.X-start.X) > 35 && (start.Y-end.Y) > 35 {
						out = 'ё'
					}
				}
				if e.shiftActive {
					out = []rune(strings.ToUpper(string(out)))[0]
					e.shiftActive = false
				}
				e.typed.WriteRune(out)
				return nil
			}
		}
	}

	for ch, rect := range snap.DirectKeys {
		if rect.Contains(start.X, start.Y) {
			out := ch
			if durMs >= 350 && ch == '#' {
				out = '№'
			}
			e.typed.WriteRune(out)
			return nil
		}
	}
	return nil
}

func errPointOutsideTarget(pt uinput.TouchPoint, b Rect) error {
	return &outsideBoundsError{pt: pt, b: b}
}

type outsideBoundsError struct {
	pt uinput.TouchPoint
	b  Rect
}

func (e *outsideBoundsError) Error() string {
	return "touch point outside target key bounds"
}

func TestPlanAndExecuteTypeSequence_MixedStringsViaPureUinput(t *testing.T) {
	cases := []struct {
		name         string
		initialLang  Lang
		initialShift bool
		input        string
	}{
		{
			name:         "auto_cap_english_with_digits",
			initialLang:  LangEN,
			initialShift: true,
			input:        "PhoneFarm Pixel 10a",
		},
		{
			name:         "password_mixed_case_and_symbols",
			initialLang:  LangEN,
			initialShift: false,
			input:        "PfLive!Pass2026",
		},
		{
			name:         "email_address",
			initialLang:  LangEN,
			initialShift: false,
			input:        "phonefarm.pixel10a.live@mailinator.com",
		},
		{
			name:         "russian_and_english_note_with_numero_and_symbols",
			initialLang:  LangEN,
			initialShift: true,
			input:        "Привет, PhoneFarm! Заметка №1 (UTF-8 & тест !@#$%?)",
		},
		{
			name:         "russian_yo_and_hard_sign_long_press",
			initialLang:  LangRU,
			initialShift: false,
			input:        "Ёлка и подъезд",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			env := newSimulatedGboardEnv(tc.initialLang, tc.initialShift)
			typer := NewBiometricTyper(TyperConfig{
				Seed:     42,
				FastMode: true,
			}, env.Snapshot, env.Inject)

			items := make([]KeystrokeSpec, 0, len([]rune(tc.input)))
			for _, r := range tc.input {
				items = append(items, KeystrokeSpec{Char: string(r), DelayBeforeMs: 75, HoldMs: 52})
			}

			if err := typer.TypeSequence(items); err != nil {
				t.Fatalf("TypeSequence(%q) error: %v", tc.input, err)
			}
			if got := env.typed.String(); got != tc.input {
				t.Fatalf("typed mismatch:\n got: %q\nwant: %q", got, tc.input)
			}
			if len(env.gestures) < len([]rune(tc.input)) {
				t.Fatalf("expected at least %d physical /dev/uinput gestures, got %d", len([]rune(tc.input)), len(env.gestures))
			}
			for i, g := range env.gestures {
				if len(g) < 3 {
					t.Fatalf("gesture %d too short (%d points); expected multi-point biometric curve", i, len(g))
				}
				if g[len(g)-1].Pressure != 0 {
					t.Fatalf("gesture %d must end with zero-pressure finger lift", i)
				}
				if math.IsNaN(g[0].X) || math.IsNaN(g[0].Y) {
					t.Fatalf("gesture %d contains NaN coordinates", i)
				}
			}
			if len(env.feedbacks) != len(env.gestures) {
				t.Fatalf("expected 1 TouchFeedbackEvent per physical key tap: got %d vs %d", len(env.feedbacks), len(env.gestures))
			}
		})
	}
}

func TestTypeSequence_UriOrEmailFieldWithoutGlobeKeyUsesSpaceLongPressPicker(t *testing.T) {
	env := newSimulatedGboardEnv(LangRU, false)
	env.hideGlobeUri = true // `/` occupies the 🌐 slot on Russian URI/Email keyboard!

	pickerXML := `<?xml version='1.0' encoding='UTF-8' standalone='yes' ?>
<hierarchy rotation="0">
  <node index="0" text="Изменение способа ввода" package="android" class="android.widget.TextView" bounds="[120,860][960,940]" />
  <node index="1" text="Английский (США)" package="android" class="android.widget.TextView" clickable="true" bounds="[120,980][960,1110]" />
  <node index="2" text="Русский (Россия)" package="android" class="android.widget.TextView" clickable="true" bounds="[120,1120][960,1250]" />
</hierarchy>`

	typer := NewBiometricTyper(TyperConfig{
		Seed:     19,
		FastMode: true,
		SelectLanguageFromPickerFn: func(target Lang) (Rect, bool) {
			if !env.pickerOpen {
				return Rect{}, false
			}
			return FindLanguagePickerOptionBounds([]byte(pickerXML), target)
		},
	}, env.Snapshot, env.Inject)

	targetText := "PhoneFarm Pixel 10a"
	items := make([]KeystrokeSpec, 0, len(targetText))
	for _, r := range targetText {
		items = append(items, KeystrokeSpec{Char: string(r), DelayBeforeMs: 70, HoldMs: 52})
	}

	if err := typer.TypeSequence(items); err != nil {
		t.Fatalf("TypeSequence on URI/Email keyboard without 🌐 failed: %v", err)
	}
	if got := env.typed.String(); got != targetText {
		t.Fatalf("typed mismatch (must NEVER contain spurious '///'):\n got: %q\nwant: %q", got, targetText)
	}
}

func TestReadPfImeDaemonPacket_Framing(t *testing.T) {
	var stream bytes.Buffer
	jpg := []byte{0xff, 0xd8, 0xff, 0xe0, 0x11, 0x22, 0xff, 0xd9}
	var lenHdr [4]byte
	binary.BigEndian.PutUint32(lenHdr[:], uint32(len(jpg)))
	stream.Write(lenHdr[:])
	stream.Write(jpg)

	// Empty 0-byte packet
	binary.BigEndian.PutUint32(lenHdr[:], 0)
	stream.Write(lenHdr[:])

	pkt1, err := ReadPfImeDaemonPacket(&stream)
	if err != nil {
		t.Fatalf("ReadPfImeDaemonPacket(1): %v", err)
	}
	if !bytes.Equal(pkt1, jpg) {
		t.Fatalf("pkt1 mismatch: %x != %x", pkt1, jpg)
	}

	pkt2, err := ReadPfImeDaemonPacket(&stream)
	if err != nil {
		t.Fatalf("ReadPfImeDaemonPacket(2): %v", err)
	}
	if len(pkt2) != 0 {
		t.Fatalf("expected 0-byte packet, got %d", len(pkt2))
	}
}

func TestPatchGboardPreferencesXML_Idempotent(t *testing.T) {
	stockXML := `<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
    <int name="app_version" value="175827722" />
    <boolean name="show_language_switch_key" value="false" />
    <string name="current_input_method_entry">en-US:qwerty</string>
    <string name="enabled_input_method_entries"></string>
    <string name="enabled_ime_language_tags">en-US</string>
</map>
`
	patched, changed := PatchGboardPreferencesXML(stockXML)
	if !changed {
		t.Fatalf("expected stock single-language XML to be patched")
	}
	for _, needle := range []string{
		`<string name="enabled_input_method_entries">en-US:qwerty;ru-RU:russian</string>`,
		`<string name="enabled_ime_language_tags">en-US;ru</string>`,
		`<boolean name="show_language_switch_key" value="true" />`,
		`<boolean name="show_emoji_switch_key" value="false" />`,
		`<boolean name="enable_popup_on_keypress" value="true" />`,
		`<boolean name="pref_key_auto_correction" value="false" />`,
		`<boolean name="return_to_prime_after_apostrophe" value="false" />`,
	} {
		if !strings.Contains(patched, needle) {
			t.Fatalf("patched XML missing %s:\n%s", needle, patched)
		}
	}

	patched2, changed2 := PatchGboardPreferencesXML(patched)
	if changed2 || patched2 != patched {
		t.Fatalf("expected PatchGboardPreferencesXML to be idempotent on second call")
	}
}

func TestPressOpenKeyboardKey_EnterAndBackspaceViaUinput(t *testing.T) {
	env := newSimulatedGboardEnv(LangEN, false)
	env.typed.WriteString("helloX")

	typer := NewBiometricTyper(TyperConfig{Seed: 7, FastMode: true}, env.Snapshot, env.Inject)
	if err := typer.TapSpecialKey(RoleDelete); err != nil {
		t.Fatalf("TapSpecialKey(RoleDelete): %v", err)
	}
	if err := typer.TapSpecialKey(RoleEnter); err != nil {
		t.Fatalf("TapSpecialKey(RoleEnter): %v", err)
	}
	if got := env.typed.String(); got != "hello\n" {
		t.Fatalf("after Backspace+Enter got %q, want %q", got, "hello\n")
	}
}
