// Package gboard implements real biometric /dev/uinput key tapping on Android's stock
// Gboard (com.google.android.inputmethod.latin) across English (QWERTY), Russian (ЙЦУКЕН),
// digits, symbol pages (?123 and =\<), Shift, Space, Backspace, Enter/Action, and IME Nav Bar.
package gboard

import (
	"bytes"
	"encoding/xml"
	"fmt"
	"io"
	"math"
	"regexp"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf8"

	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/uinput"
)

const GboardPackage = "com.google.android.inputmethod.latin"

type Lang string

const (
	LangEN Lang = "en"
	LangRU Lang = "ru"
)

type Page string

const (
	PagePrime Page = "prime"
	PageSym1  Page = "sym1"
	PageSym2  Page = "sym2"
)

type KeyRole string

const (
	RoleShift        KeyRole = "shift"
	RoleDelete       KeyRole = "delete"
	RoleSymbol       KeyRole = "symbol"
	RoleMoreSymbols  KeyRole = "more_symbols"
	RoleBackToPrime  KeyRole = "back_to_prime"
	RoleNextLanguage KeyRole = "next_language"
	RoleSpace        KeyRole = "space"
	RoleEnter        KeyRole = "enter"
	RoleHideKeyboard KeyRole = "hide_keyboard"
)

// Rect represents pixel coordinates [Left, Top, Right, Bottom] on the physical touchscreen.
type Rect struct {
	Left   int `json:"left"`
	Top    int `json:"top"`
	Right  int `json:"right"`
	Bottom int `json:"bottom"`
}

func (r Rect) Width() int  { return r.Right - r.Left }
func (r Rect) Height() int { return r.Bottom - r.Top }

func (r Rect) Center() (float64, float64) {
	return float64(r.Left+r.Right) / 2.0, float64(r.Top+r.Bottom) / 2.0
}

func (r Rect) Contains(x, y float64) bool {
	return x >= float64(r.Left) && x <= float64(r.Right) &&
		y >= float64(r.Top) && y <= float64(r.Bottom)
}

func (r Rect) ContainsRect(other Rect) bool {
	return other.Left >= r.Left && other.Right <= r.Right &&
		other.Top >= r.Top && other.Bottom <= r.Bottom
}

// KeyboardSnapshot holds the live parsed state and exact key bounds of an open Gboard window.
type KeyboardSnapshot struct {
	Holder       Rect
	Lang         Lang
	Page         Page
	ShiftActive  bool
	FromLiveDump bool
	LetterKeys   map[rune]Rect    // normalized lowercase rune -> key bounds (prime page)
	DirectKeys   map[rune]Rect    // non-letter rune (digits, punctuation, symbols) -> key bounds
	RoleKeys     map[KeyRole]Rect // special functional keys -> key bounds
}

// TouchFeedbackEvent mirrors PFDP/1.0 `event.input.touch_feedback` for real-time Web Dashboard motorics dots.
type TouchFeedbackEvent struct {
	GestureKind  string              `json:"gesture_kind"`
	KeyLabel     string              `json:"key_label"`
	FittsDelayMs int                 `json:"fitts_delay_ms"`
	TargetBounds *Rect               `json:"target_bounds,omitempty"`
	Points       []uinput.TouchPoint `json:"points"`
}

// KeystrokeSpec mirrors PFDP/1.0 `KeystrokeItem`.
type KeystrokeSpec struct {
	Char          string `json:"char"`
	DelayBeforeMs int    `json:"delay_before_ms"`
	HoldMs        int    `json:"hold_ms"`
}

var xmlBoundsRe = regexp.MustCompile(`\[(\d+),(\d+)\]\[(\d+),(\d+)\]`)

var spokenSymbolDescriptions = map[string]rune{
	"underline":                     '_',
	"underscore":                    '_',
	"нижнее подчеркивание":          '_',
	"dash":                          '-',
	"hyphen":                        '-',
	"minus":                         '-',
	"дефис":                         '-',
	"минус":                         '-',
	"plus":                          '+',
	"плюс":                          '+',
	"left parenthesis":              '(',
	"open parenthesis":              '(',
	"открывающая скобка":            '(',
	"левая круглая скобка":          '(',
	"right parenthesis":             ')',
	"close parenthesis":             ')',
	"закрывающая скобка":            ')',
	"правая круглая скобка":         ')',
	"slash":                         '/',
	"forward slash":                 '/',
	"косая черта":                   '/',
	"backslash":                     '\\',
	"обратная косая черта":          '\\',
	"apostrophe":                    '\'',
	"single quote":                  '\'',
	"апостроф":                      '\'',
	"quotation mark":                '"',
	"double quote":                  '"',
	"кавычка":                       '"',
	"двойная кавычка":               '"',
	"colon":                         ':',
	"двоеточие":                     ':',
	"semicolon":                     ';',
	"точка с запятой":               ';',
	"exclamation":                   '!',
	"exclamation mark":              '!',
	"восклицательный знак":          '!',
	"question mark":                 '?',
	"вопросительный знак":           '?',
	"comma":                         ',',
	"запятая":                       ',',
	"period":                        '.',
	"dot":                           '.',
	"full stop":                     '.',
	"точка":                         '.',
	"at":                            '@',
	"at sign":                       '@',
	"коммерческое эт":               '@',
	"hash":                          '#',
	"number sign":                   '#',
	"pound":                         '#',
	"решетка":                       '#',
	"dollar":                        '$',
	"dollar sign":                   '$',
	"доллар":                        '$',
	"ruble":                         '₽',
	"ruble sign":                    '₽',
	"рубль":                         '₽',
	"знак рубля":                    '₽',
	"percent":                       '%',
	"процент":                       '%',
	"ampersand":                     '&',
	"амперсанд":                     '&',
	"asterisk":                      '*',
	"star":                          '*',
	"звездочка":                     '*',
	"tilde":                         '~',
	"тильда":                        '~',
	"grave accent":                  '`',
	"backtick":                      '`',
	"гравис":                        '`',
	"vertical line":                 '|',
	"pipe":                          '|',
	"вертикальная черта":            '|',
	"circumflex accent":             '^',
	"caret":                         '^',
	"циркумфлекс":                   '^',
	"equals":                        '=',
	"equal sign":                    '=',
	"равно":                         '=',
	"знак равенства":                '=',
	"left curly bracket":            '{',
	"open curly bracket":            '{',
	"открывающая фигурная скобка":   '{',
	"right curly bracket":           '}',
	"close curly bracket":           '}',
	"закрывающая фигурная скобка":   '}',
	"left square bracket":           '[',
	"open square bracket":           '[',
	"открывающая квадратная скобка": '[',
	"right square bracket":          ']',
	"close square bracket":          ']',
	"закрывающая квадратная скобка": ']',
	"less-than sign":                '<',
	"знак \"меньше\"":               '<',
	"знак меньше":                   '<',
	"greater-than sign":             '>',
	"знак \"больше\"":               '>',
	"знак больше":                   '>',
	"section sign":                  '§',
	"знак параграфа":                '§',
	"bullet":                        '•',
	"маркер списка":                 '•',
	"check mark":                    '✓',
	"флажок":                        '✓',
	"increment":                     '∆',
	"square root":                   '√',
	"квадратный корень":             '√',
	"numero sign":                   '№',
	"знак номера":                   '№',
}

func decodeKeyLabelRune(desc, text string) (rune, bool) {
	for _, candidate := range []string{strings.TrimSpace(desc), strings.TrimSpace(text)} {
		if candidate == "" {
			continue
		}
		if utf8.RuneCountInString(candidate) == 1 {
			r, _ := utf8.DecodeRuneInString(candidate)
			return r, true
		}
		if mapped, ok := spokenSymbolDescriptions[strings.ToLower(candidate)]; ok {
			return mapped, true
		}
	}
	return 0, false
}

func isCyrillicRune(r rune) bool {
	return (r >= 'а' && r <= 'я') || (r >= 'А' && r <= 'Я') || r == 'ё' || r == 'Ё'
}

func isLatinLetter(r rune) bool {
	return (r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z')
}

type rawParsedKey struct {
	shortID  string
	desc     string
	text     string
	selected bool
	bounds   Rect
}

// FindLanguagePickerOptionBounds locates the target language row (EN or RU) inside Android's
// "Change keyboard / Изменение способа ввода" picker dialog opened via Spacebar long-press.
func FindLanguagePickerOptionBounds(raw []byte, target Lang) (Rect, bool) {
	idx := bytes.Index(raw, []byte("<?xml"))
	if idx == -1 {
		idx = bytes.Index(raw, []byte("<hierarchy"))
	}
	if idx > 0 {
		raw = raw[idx:]
	}

	var needles []string
	if target == LangRU {
		needles = []string{"русск", "russian", "ru-ru", "йцукен", "кириллиц"}
	} else {
		needles = []string{"английск", "english", "en-us", "qwerty", "латиниц"}
	}

	dec := xml.NewDecoder(bytes.NewReader(raw))
	var fallback Rect
	hasFallback := false

	for {
		tok, err := dec.Token()
		if err == io.EOF {
			break
		}
		if err != nil {
			break
		}
		se, ok := tok.(xml.StartElement)
		if !ok || se.Name.Local != "node" {
			continue
		}
		attrs := make(map[string]string, len(se.Attr))
		for _, a := range se.Attr {
			attrs[a.Name.Local] = a.Value
		}
		m := xmlBoundsRe.FindStringSubmatch(attrs["bounds"])
		if len(m) != 5 {
			continue
		}
		l, _ := strconv.Atoi(m[1])
		t, _ := strconv.Atoi(m[2])
		r, _ := strconv.Atoi(m[3])
		b, _ := strconv.Atoi(m[4])
		rect := Rect{Left: l, Top: t, Right: r, Bottom: b}
		if rect.Width() < 60 || rect.Height() < 32 {
			continue
		}

		combined := strings.ToLower(strings.TrimSpace(attrs["text"] + " " + attrs["content-desc"]))
		if combined == "" {
			continue
		}
		matched := false
		for _, needle := range needles {
			if strings.Contains(combined, needle) {
				matched = true
				break
			}
		}
		if !matched {
			continue
		}
		if attrs["clickable"] == "true" {
			return rect, true
		}
		if !hasFallback {
			fallback = rect
			hasFallback = true
		}
	}
	return fallback, hasFallback
}

// CalibratedHideKeyboardNavBounds computes the physical Android 17 bottom-left IME `⌄` chevron
// bounds (`android:id/input_method_nav_back`) below `keyboard_holder`.
func CalibratedHideKeyboardNavBounds(holder Rect) Rect {
	if holder.Width() <= 0 || holder.Height() <= 0 {
		holder = Rect{Left: 0, Top: 1459, Right: 1080, Bottom: 2276}
	}
	w := float64(holder.Width())
	return Rect{
		Left:   holder.Left + int(math.Round(0.084*w)),
		Top:    holder.Bottom + 22,
		Right:  holder.Left + int(math.Round(0.254*w)),
		Bottom: holder.Bottom + 148,
	}
}

// ParseWindowDumpXML parses an interactive multi-window XML dump (from `pf_ime.dex` or
// `uiautomator dump --windows`) and extracts the open Gboard key map and active state.
func ParseWindowDumpXML(raw []byte) (*KeyboardSnapshot, error) {
	idx := bytes.Index(raw, []byte("<?xml"))
	if idx == -1 {
		idx = bytes.Index(raw, []byte("<hierarchy"))
	}
	if idx > 0 {
		raw = raw[idx:]
	}

	dec := xml.NewDecoder(bytes.NewReader(raw))
	var holder Rect
	hasHolder := false
	keys := make([]rawParsedKey, 0, 46)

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
		if attrs["package"] != GboardPackage {
			continue
		}

		m := xmlBoundsRe.FindStringSubmatch(attrs["bounds"])
		if len(m) != 5 {
			continue
		}
		l, _ := strconv.Atoi(m[1])
		t, _ := strconv.Atoi(m[2])
		r, _ := strconv.Atoi(m[3])
		b, _ := strconv.Atoi(m[4])
		if (r-l) < 10 || (b-t) < 10 {
			continue
		}
		rect := Rect{Left: l, Top: t, Right: r, Bottom: b}

		shortID := attrs["resource-id"]
		if slashIdx := strings.LastIndex(shortID, "/"); slashIdx >= 0 {
			shortID = shortID[slashIdx+1:]
		}
		if shortID == "keyboard_holder" {
			holder = rect
			hasHolder = true
			continue
		}
		if attrs["clickable"] != "true" {
			continue
		}
		if shortID == "" || strings.HasPrefix(shortID, "key_pos_header") {
			continue
		}

		keys = append(keys, rawParsedKey{
			shortID:  shortID,
			desc:     attrs["content-desc"],
			text:     attrs["text"],
			selected: attrs["selected"] == "true",
			bounds:   rect,
		})
	}

	if len(keys) < 6 {
		return nil, fmt.Errorf("gboard window not open (found %d clickable keys)", len(keys))
	}

	if !hasHolder {
		holder = Rect{Left: math.MaxInt32, Top: math.MaxInt32, Right: 0, Bottom: 0}
		for _, k := range keys {
			if k.shortID == "input_method_nav_back" || k.shortID == "input_method_nav_ime_switcher" {
				continue
			}
			if k.bounds.Left < holder.Left {
				holder.Left = k.bounds.Left
			}
			if k.bounds.Top < holder.Top {
				holder.Top = k.bounds.Top
			}
			if k.bounds.Right > holder.Right {
				holder.Right = k.bounds.Right
			}
			if k.bounds.Bottom > holder.Bottom {
				holder.Bottom = k.bounds.Bottom
			}
		}
	}

	snap := &KeyboardSnapshot{
		Holder:       holder,
		Lang:         LangEN,
		Page:         PagePrime,
		FromLiveDump: true,
		LetterKeys:   make(map[rune]Rect, 36),
		DirectKeys:   make(map[rune]Rect, 36),
		RoleKeys:     make(map[KeyRole]Rect, 9),
	}

	hasBackToPrime := false
	var shiftKey *rawParsedKey
	upperLetterCount := 0
	lowerLetterCount := 0
	cyrillicCount := 0

	for i := range keys {
		k := &keys[i]
		switch k.shortID {
		case "input_method_nav_back":
			snap.RoleKeys[RoleHideKeyboard] = k.bounds
		case "input_method_nav_ime_switcher":
			continue
		case "key_pos_back_to_prime":
			hasBackToPrime = true
			snap.RoleKeys[RoleBackToPrime] = k.bounds
		case "key_pos_switch_to_symbol":
			snap.RoleKeys[RoleSymbol] = k.bounds
		case "key_pos_del":
			snap.RoleKeys[RoleDelete] = k.bounds
		case "key_pos_space":
			snap.RoleKeys[RoleSpace] = k.bounds
			snap.DirectKeys[' '] = k.bounds
		case "key_pos_ime_action":
			snap.RoleKeys[RoleEnter] = k.bounds
			snap.DirectKeys['\n'] = k.bounds
		case "key_pos_switch_to_next_language":
			lowDesc := strings.ToLower(k.desc)
			if !strings.Contains(lowDesc, "emoji") && !strings.Contains(lowDesc, "эмодзи") {
				snap.RoleKeys[RoleNextLanguage] = k.bounds
			}
		case "key_pos_shift":
			shiftKey = k
		default:
			if r, ok := decodeKeyLabelRune(k.desc, k.text); ok {
				if unicode.IsLetter(r) && (isLatinLetter(r) || isCyrillicRune(r)) {
					if unicode.IsUpper(r) {
						upperLetterCount++
					} else {
						lowerLetterCount++
					}
					if isCyrillicRune(r) {
						cyrillicCount++
					}
					snap.LetterKeys[unicode.ToLower(r)] = k.bounds
				} else {
					snap.DirectKeys[r] = k.bounds
				}
			}
		}
	}

	if hasBackToPrime {
		if _, hasOne := snap.DirectKeys['1']; hasOne {
			snap.Page = PageSym1
		} else {
			snap.Page = PageSym2
		}
		if shiftKey != nil {
			snap.RoleKeys[RoleMoreSymbols] = shiftKey.bounds
		}
		applyPositionalSymbolFallbacks(snap, keys)
	} else {
		snap.Page = PagePrime
		if cyrillicCount > 0 {
			snap.Lang = LangRU
		} else {
			snap.Lang = LangEN
		}
		if shiftKey != nil {
			snap.RoleKeys[RoleShift] = shiftKey.bounds
			lowShift := strings.ToLower(shiftKey.desc)
			if shiftKey.selected ||
				strings.Contains(lowShift, "enabled") ||
				strings.Contains(lowShift, "locked") ||
				strings.Contains(lowShift, "включ") {
				snap.ShiftActive = true
			}
		}
		if upperLetterCount > lowerLetterCount && upperLetterCount > 0 {
			snap.ShiftActive = true
		} else if lowerLetterCount > upperLetterCount && lowerLetterCount > 0 {
			snap.ShiftActive = false
		}
	}

	return snap, nil
}

func applyPositionalSymbolFallbacks(snap *KeyboardSnapshot, keys []rawParsedKey) {
	var slotMap map[string]rune
	if snap.Page == PageSym1 {
		slotMap = map[string]rune{
			"D01": '1', "D02": '2', "D03": '3', "D04": '4', "D05": '5',
			"D06": '6', "D07": '7', "D08": '8', "D09": '9', "D10": '0',
			"C01": '@', "C02": '#', "C04": '_', "C05": '&', "C06": '-',
			"C07": '+', "C08": '(', "C09": ')', "C10": '/',
			"B01": '*', "B02": '"', "B03": '\'', "B04": ':', "B05": ';',
			"B06": '!', "B07": '?', "A02": ',', "A08": '.',
		}
	} else {
		slotMap = map[string]rune{
			"D01": '~', "D02": '`', "D03": '|', "D06": 'π', "D07": '÷', "D08": '×',
			"C05": '^', "C06": '°', "C07": '=', "C08": '{', "C09": '}', "C10": '\\',
			"B01": '%', "B06": '[', "B07": ']', "A02": '<', "A08": '>',
		}
	}
	for _, k := range keys {
		if r, ok := slotMap[k.shortID]; ok {
			if _, exists := snap.DirectKeys[r]; !exists {
				snap.DirectKeys[r] = k.bounds
			}
		}
	}
}

// BuildCalibratedSnapshot constructs an exact geometric Gboard key grid inside `holder`
// (calibrated against Google Pixel 10a 1080x2424 Gboard `versionCode=175827722`).
func BuildCalibratedSnapshot(holder Rect, lang Lang, page Page, shiftActive bool) *KeyboardSnapshot {
	if holder.Width() <= 0 || holder.Height() <= 0 {
		holder = Rect{Left: 0, Top: 1459, Right: 1080, Bottom: 2276}
	}
	w := float64(holder.Width())
	h := float64(holder.Height())

	// Header strip occupies top ~18.1% of keyboard_holder (1459..1607 out of 1459..2276 = 148/817).
	gridTop := float64(holder.Top) + h*0.181
	rowH := (float64(holder.Bottom) - gridTop) / 4.0

	rowBounds := func(rowIdx int, x0Frac, x1Frac float64) Rect {
		y0 := int(math.Round(gridTop + float64(rowIdx)*rowH))
		y1 := int(math.Round(gridTop + float64(rowIdx+1)*rowH))
		if rowIdx == 3 {
			y1 = holder.Bottom
		}
		x0 := holder.Left + int(math.Round(x0Frac*w))
		x1 := holder.Left + int(math.Round(x1Frac*w))
		return Rect{Left: x0, Top: y0, Right: x1, Bottom: y1}
	}

	snap := &KeyboardSnapshot{
		Holder:      holder,
		Lang:        lang,
		Page:        page,
		ShiftActive: shiftActive && page == PagePrime,
		LetterKeys:  make(map[rune]Rect, 36),
		DirectKeys:  make(map[rune]Rect, 36),
		RoleKeys:    make(map[KeyRole]Rect, 8),
	}

	fillUniformRow := func(rowIdx int, chars []rune, leftMarginFrac, rightMarginFrac float64, asLetters bool) {
		n := len(chars)
		span := (1.0 - leftMarginFrac - rightMarginFrac) / float64(n)
		for i, ch := range chars {
			x0 := leftMarginFrac + float64(i)*span
			x1 := x0 + span
			b := rowBounds(rowIdx, x0, x1)
			if asLetters {
				snap.LetterKeys[ch] = b
			} else {
				snap.DirectKeys[ch] = b
			}
		}
	}

	switch page {
	case PagePrime:
		if lang == LangRU {
			fillUniformRow(0, []rune("йцукенгшщзх"), 0.005, 0.005, true)
			fillUniformRow(1, []rune("фывапролджэ"), 0.005, 0.005, true)
			snap.RoleKeys[RoleShift] = rowBounds(2, 0.005, 0.116)
			fillUniformRow(2, []rune("ячсмитьбю"), 0.116, 0.116, true)
			snap.RoleKeys[RoleDelete] = rowBounds(2, 0.884, 0.995)
		} else {
			fillUniformRow(0, []rune("qwertyuiop"), 0.005, 0.005, true)
			fillUniformRow(1, []rune("asdfghjkl"), 0.050, 0.050, true)
			snap.RoleKeys[RoleShift] = rowBounds(2, 0.005, 0.153)
			fillUniformRow(2, []rune("zxcvbnm"), 0.153, 0.153, true)
			snap.RoleKeys[RoleDelete] = rowBounds(2, 0.847, 0.995)
		}
		snap.RoleKeys[RoleSymbol] = rowBounds(3, 0.005, 0.153)
		snap.DirectKeys[','] = rowBounds(3, 0.153, 0.252)
		snap.RoleKeys[RoleNextLanguage] = rowBounds(3, 0.252, 0.351)
		spaceRect := rowBounds(3, 0.351, 0.747)
		snap.RoleKeys[RoleSpace] = spaceRect
		snap.DirectKeys[' '] = spaceRect
		snap.DirectKeys['.'] = rowBounds(3, 0.747, 0.846)
		enterRect := rowBounds(3, 0.846, 0.995)
		snap.RoleKeys[RoleEnter] = enterRect
		snap.DirectKeys['\n'] = enterRect

	case PageSym1:
		fillUniformRow(0, []rune("1234567890"), 0.005, 0.005, false)
		rowC := []rune("@#$_&-+()/")
		if lang == LangRU {
			rowC = []rune("@#₽_&-+()/")
		}
		fillUniformRow(1, rowC, 0.005, 0.005, false)
		snap.RoleKeys[RoleMoreSymbols] = rowBounds(2, 0.005, 0.153)
		fillUniformRow(2, []rune(`*"':;!?`), 0.153, 0.153, false)
		snap.RoleKeys[RoleDelete] = rowBounds(2, 0.847, 0.995)

		snap.RoleKeys[RoleBackToPrime] = rowBounds(3, 0.005, 0.153)
		snap.DirectKeys[','] = rowBounds(3, 0.153, 0.252)
		spaceRect := rowBounds(3, 0.351, 0.747)
		snap.RoleKeys[RoleSpace] = spaceRect
		snap.DirectKeys[' '] = spaceRect
		snap.DirectKeys['.'] = rowBounds(3, 0.747, 0.846)
		enterRect := rowBounds(3, 0.846, 0.995)
		snap.RoleKeys[RoleEnter] = enterRect
		snap.DirectKeys['\n'] = enterRect

	case PageSym2:
		fillUniformRow(0, []rune("~`|•√π÷×§∆"), 0.005, 0.005, false)
		rowC := []rune(`£¢€¥^°={}\`)
		if lang == LangRU {
			rowC = []rune(`£€$¢^°={}\`)
		}
		fillUniformRow(1, rowC, 0.005, 0.005, false)
		snap.RoleKeys[RoleMoreSymbols] = rowBounds(2, 0.005, 0.153)
		fillUniformRow(2, []rune("%©®™✓[]"), 0.153, 0.153, false)
		snap.RoleKeys[RoleDelete] = rowBounds(2, 0.847, 0.995)

		snap.RoleKeys[RoleBackToPrime] = rowBounds(3, 0.005, 0.153)
		snap.DirectKeys['<'] = rowBounds(3, 0.153, 0.252)
		spaceRect := rowBounds(3, 0.351, 0.747)
		snap.RoleKeys[RoleSpace] = spaceRect
		snap.DirectKeys[' '] = spaceRect
		snap.DirectKeys['>'] = rowBounds(3, 0.747, 0.846)
		enterRect := rowBounds(3, 0.846, 0.995)
		snap.RoleKeys[RoleEnter] = enterRect
		snap.DirectKeys['\n'] = enterRect
	}

	return snap
}
