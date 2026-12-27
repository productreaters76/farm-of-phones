package gboard

import (
	"fmt"
	"math"
	"math/rand"
	"time"
	"unicode"
	"unicode/utf8"

	"github.com/productreaters76/farm-of-phones/device_agent_android/internal/uinput"
)

// SnapshotFunc reads the current open Gboard window state and key bounds.
type SnapshotFunc func() (*KeyboardSnapshot, error)

// InjectFunc writes a single physical key gesture to `/dev/uinput` and broadcasts dashboard feedback.
type InjectFunc func(points []uinput.TouchPoint, feedback TouchFeedbackEvent) error

// TyperConfig tunes biometric Gaussian spread, Fitts's Law flight timing, and test fast-forwarding.
type TyperConfig struct {
	Seed                       int64
	GaussianSigma              float64
	FittsBaseMs                float64
	FittsSlopeMs               float64
	LayoutSettleDelay          time.Duration
	FastMode                   bool
	SelectLanguageFromPickerFn func(target Lang) (Rect, bool)
}

type pageCacheKey struct {
	lang Lang
	page Page
}

// BiometricTyper plans and executes 100% physical `/dev/uinput` touches across Gboard keys.
type BiometricTyper struct {
	cfg        TyperConfig
	rng        *rand.Rand
	snapshotFn SnapshotFunc
	injectFn   InjectFunc
	lastPoint  *[2]float64
}

func NewBiometricTyper(cfg TyperConfig, snapshotFn SnapshotFunc, injectFn InjectFunc) *BiometricTyper {
	seed := cfg.Seed
	if seed == 0 {
		seed = time.Now().UnixNano()
	}
	if cfg.GaussianSigma <= 0 {
		cfg.GaussianSigma = 0.16
	}
	if cfg.FittsBaseMs <= 0 {
		cfg.FittsBaseMs = 42.0
	}
	if cfg.FittsSlopeMs <= 0 {
		cfg.FittsSlopeMs = 28.0
	}
	if cfg.LayoutSettleDelay <= 0 {
		cfg.LayoutSettleDelay = 165 * time.Millisecond
	}
	return &BiometricTyper{
		cfg:        cfg,
		rng:        rand.New(rand.NewSource(seed)),
		snapshotFn: snapshotFn,
		injectFn:   injectFn,
	}
}

func (t *BiometricTyper) samplePointInKey(bounds Rect) (float64, float64) {
	cx, cy := bounds.Center()
	w := math.Max(float64(bounds.Width()), 8.0)
	h := math.Max(float64(bounds.Height()), 8.0)

	// Truncated 2D Gaussian inside [22%..78%] safe interior of the key so touches never bleed into adjacent keys.
	maxDx := w * 0.28
	maxDy := h * 0.28
	dx := t.rng.NormFloat64() * (w * t.cfg.GaussianSigma)
	dy := t.rng.NormFloat64() * (h * t.cfg.GaussianSigma)
	if dx < -maxDx {
		dx = -maxDx
	} else if dx > maxDx {
		dx = maxDx
	}
	if dy < -maxDy {
		dy = -maxDy
	} else if dy > maxDy {
		dy = maxDy
	}
	return math.Round((cx+dx)*10) / 10, math.Round((cy+dy)*10) / 10
}

func (t *BiometricTyper) computeFittsDelayMs(targetX, targetY float64, targetBounds Rect, hintDelayMs int) int {
	keySize := math.Max(float64(minInt(targetBounds.Width(), targetBounds.Height())), 32.0)
	fittsMs := t.cfg.FittsBaseMs
	if t.lastPoint != nil {
		dist := math.Hypot(targetX-t.lastPoint[0], targetY-t.lastPoint[1])
		fittsMs = t.cfg.FittsBaseMs + t.cfg.FittsSlopeMs*math.Log2(dist/keySize+1.0)
	}
	base := fittsMs
	if hintDelayMs > 0 {
		base = 0.55*fittsMs + 0.45*float64(hintDelayMs)
	}
	jitter := t.rng.NormFloat64() * 11.0
	delay := int(math.Round(base + jitter))
	if delay < 32 {
		delay = 32
	}
	if delay > 340 {
		delay = 340
	}
	return delay
}

func minInt(a, b int) int {
	if a < b {
		return a
	}
	return b
}

func (t *BiometricTyper) tapKey(bounds Rect, label string, hintDelayMs, holdMs int) error {
	x, y := t.samplePointInKey(bounds)
	fittsMs := t.computeFittsDelayMs(x, y, bounds, hintDelayMs)
	if hintDelayMs > fittsMs {
		fittsMs = hintDelayMs
	}
	if !t.cfg.FastMode && fittsMs > 0 {
		time.Sleep(time.Duration(fittsMs) * time.Millisecond)
	}

	if holdMs < 46 {
		holdMs = 50 + t.rng.Intn(20)
	} else if holdMs > 130 {
		holdMs = 130
	}
	mid1 := int(math.Max(15, math.Round(float64(holdMs)*0.44)))
	mid2 := int(math.Max(float64(mid1+10), math.Round(float64(holdMs)*0.86)))
	if mid2 >= holdMs {
		holdMs = mid2 + 8
	}

	tremorX := (t.rng.Float64() - 0.5) * 0.9
	tremorY := (t.rng.Float64() - 0.5) * 0.9
	points := []uinput.TouchPoint{
		{TOffsetMs: 0, X: x, Y: y, Pressure: 0.46, TouchMajor: 11.2},
		{TOffsetMs: mid1, X: math.Round((x+tremorX)*10) / 10, Y: math.Round((y+tremorY)*10) / 10, Pressure: 0.82, TouchMajor: 14.4},
		{TOffsetMs: mid2, X: math.Round((x+tremorX*1.2)*10) / 10, Y: math.Round((y+tremorY*1.2)*10) / 10, Pressure: 0.56, TouchMajor: 12.1},
		{TOffsetMs: holdMs, X: math.Round((x+tremorX)*10) / 10, Y: math.Round((y+tremorY)*10) / 10, Pressure: 0.0, TouchMajor: 0.0},
	}

	bCopy := bounds
	fb := TouchFeedbackEvent{
		GestureKind:  "tap",
		KeyLabel:     label,
		FittsDelayMs: fittsMs,
		TargetBounds: &bCopy,
		Points:       points,
	}
	t.lastPoint = &[2]float64{x, y}
	return t.injectFn(points, fb)
}

func (t *BiometricTyper) longPressKeyInPlace(bounds Rect, label string, hintDelayMs, holdMs int) error {
	x, y := t.samplePointInKey(bounds)
	fittsMs := t.computeFittsDelayMs(x, y, bounds, hintDelayMs)
	if !t.cfg.FastMode && fittsMs > 0 {
		time.Sleep(time.Duration(fittsMs) * time.Millisecond)
	}
	if holdMs < 410 {
		holdMs = 435
	}
	points := []uinput.TouchPoint{
		{TOffsetMs: 0, X: x, Y: y, Pressure: 0.48, TouchMajor: 11.5},
		{TOffsetMs: 90, X: x + 0.3, Y: y + 0.2, Pressure: 0.84, TouchMajor: 14.8},
		{TOffsetMs: 250, X: x - 0.2, Y: y + 0.4, Pressure: 0.86, TouchMajor: 15.0},
		{TOffsetMs: holdMs - 14, X: x + 0.1, Y: y + 0.1, Pressure: 0.64, TouchMajor: 12.8},
		{TOffsetMs: holdMs, X: x + 0.1, Y: y + 0.1, Pressure: 0.0, TouchMajor: 0.0},
	}
	bCopy := bounds
	fb := TouchFeedbackEvent{
		GestureKind:  "long_press",
		KeyLabel:     label,
		FittsDelayMs: fittsMs,
		TargetBounds: &bCopy,
		Points:       points,
	}
	t.lastPoint = &[2]float64{x, y}
	return t.injectFn(points, fb)
}

func (t *BiometricTyper) longPressAndSlidePopup(bounds Rect, label string, slideDx, slideDy float64, hintDelayMs int) error {
	x, y := t.samplePointInKey(bounds)
	fittsMs := t.computeFittsDelayMs(x, y, bounds, hintDelayMs)
	if !t.cfg.FastMode && fittsMs > 0 {
		time.Sleep(time.Duration(fittsMs) * time.Millisecond)
	}
	endX := math.Round((x+slideDx)*10) / 10
	endY := math.Round((y+slideDy)*10) / 10
	midX := math.Round((x+slideDx*0.5)*10) / 10
	midY := math.Round((y+slideDy*0.5)*10) / 10

	points := []uinput.TouchPoint{
		{TOffsetMs: 0, X: x, Y: y, Pressure: 0.48, TouchMajor: 11.5},
		{TOffsetMs: 120, X: x + 0.2, Y: y + 0.2, Pressure: 0.85, TouchMajor: 14.9},
		{TOffsetMs: 380, X: x - 0.1, Y: y + 0.1, Pressure: 0.84, TouchMajor: 14.8},
		{TOffsetMs: 425, X: midX, Y: midY, Pressure: 0.78, TouchMajor: 14.0},
		{TOffsetMs: 470, X: endX, Y: endY, Pressure: 0.72, TouchMajor: 13.4},
		{TOffsetMs: 486, X: endX, Y: endY, Pressure: 0.0, TouchMajor: 0.0},
	}
	bCopy := bounds
	fb := TouchFeedbackEvent{
		GestureKind:  "swipe",
		KeyLabel:     label,
		FittsDelayMs: fittsMs,
		TargetBounds: &bCopy,
		Points:       points,
	}
	t.lastPoint = &[2]float64{endX, endY}
	return t.injectFn(points, fb)
}

func (t *BiometricTyper) settleAfterModeSwitch() {
	if !t.cfg.FastMode && t.cfg.LayoutSettleDelay > 0 {
		time.Sleep(t.cfg.LayoutSettleDelay)
	}
}

func (t *BiometricTyper) settleShortShift() {
	if !t.cfg.FastMode {
		time.Sleep(75 * time.Millisecond)
	}
}

// TapSpecialKey taps Enter (`RoleEnter`), Backspace (`RoleDelete`), or Hide Keyboard (`RoleHideKeyboard`)
// directly on the open Gboard via `/dev/uinput`.
func (t *BiometricTyper) TapSpecialKey(role KeyRole) error {
	snap, err := t.snapshotFn()
	if err != nil {
		return err
	}
	bounds, ok := snap.RoleKeys[role]
	if !ok {
		if role == RoleHideKeyboard {
			bounds = CalibratedHideKeyboardNavBounds(snap.Holder)
			ok = bounds.Width() > 10 && bounds.Height() > 10
		} else {
			fallback := BuildCalibratedSnapshot(snap.Holder, snap.Lang, snap.Page, snap.ShiftActive)
			bounds, ok = fallback.RoleKeys[role]
		}
		if !ok {
			return fmt.Errorf("gboard role key %q not found on open keyboard", role)
		}
	}
	return t.tapKey(bounds, string(role), 55, 58)
}

// TypeSequence types every rune strictly by physically tapping keys on the open Gboard via `/dev/uinput`.
func (t *BiometricTyper) TypeSequence(items []KeystrokeSpec) error {
	if len(items) == 0 {
		return nil
	}
	initialSnap, err := t.snapshotFn()
	if err != nil {
		return fmt.Errorf("gboard must be open for strict /dev/uinput typing: %w", err)
	}

	holder := initialSnap.Holder
	curLang := initialSnap.Lang
	curPage := initialSnap.Page
	shiftActive := initialSnap.ShiftActive

	cache := map[pageCacheKey]*KeyboardSnapshot{
		{lang: curLang, page: curPage}: initialSnap,
	}

	getPageSnap := func(lang Lang, page Page) (*KeyboardSnapshot, bool) {
		key := pageCacheKey{lang: lang, page: page}
		if cached, ok := cache[key]; ok {
			return cached, false
		}
		if page != PagePrime {
			cal := BuildCalibratedSnapshot(holder, lang, page, false)
			cache[key] = cal
			return cal, false
		}
		t.settleAfterModeSwitch()
		if live, sErr := t.snapshotFn(); sErr == nil && live.Page == page && live.Lang == lang {
			holder = live.Holder
			cache[key] = live
			return live, true
		}
		cal := BuildCalibratedSnapshot(holder, lang, page, false)
		cache[key] = cal
		return cal, false
	}

	roleRect := func(snap *KeyboardSnapshot, role KeyRole) (Rect, error) {
		if b, ok := snap.RoleKeys[role]; ok {
			return b, nil
		}
		cal := BuildCalibratedSnapshot(holder, curLang, curPage, shiftActive)
		if b, ok := cal.RoleKeys[role]; ok {
			return b, nil
		}
		return Rect{}, fmt.Errorf("gboard role key %q unavailable on %s/%s", role, curLang, curPage)
	}

	var prevRune rune
	needShiftRecheck := false
	typedCount := 0

	switchToPrime := func() error {
		if curPage == PagePrime {
			return nil
		}
		curSnap, _ := getPageSnap(curLang, curPage)
		b, rErr := roleRect(curSnap, RoleBackToPrime)
		if rErr != nil {
			return rErr
		}
		if err := t.tapKey(b, "ABC", 130, 60); err != nil {
			return err
		}
		t.settleAfterModeSwitch()
		curPage = PagePrime
		shiftActive = false
		if live, fresh := getPageSnap(curLang, PagePrime); fresh {
			shiftActive = live.ShiftActive
		} else if typedCount == 0 {
			needShiftRecheck = true
		}
		return nil
	}

	switchToLang := func(targetLang Lang) error {
		if err := switchToPrime(); err != nil {
			return err
		}
		if curLang == targetLang {
			return nil
		}
		for attempt := 0; attempt < 3; attempt++ {
			curSnap, _ := getPageSnap(curLang, PagePrime)
			globeBounds, hasGlobe := curSnap.RoleKeys[RoleNextLanguage]
			if !hasGlobe && !curSnap.FromLiveDump {
				cal := BuildCalibratedSnapshot(holder, curLang, curPage, shiftActive)
				globeBounds, hasGlobe = cal.RoleKeys[RoleNextLanguage]
			}

			if hasGlobe {
				if err := t.tapKey(globeBounds, "🌐", 285, 66); err != nil {
					return err
				}
				t.settleAfterModeSwitch()
			} else {
				// On URI / Email layouts Gboard replaces `🌐` with `/` or `@`!
				// Open Android's language picker via Spacebar long-press (`SpacePicker`).
				spaceBounds, rErr := roleRect(curSnap, RoleSpace)
				if rErr != nil {
					return rErr
				}
				if err := t.longPressKeyInPlace(spaceBounds, "SpacePicker", 160, 480); err != nil {
					return err
				}
				t.settleAfterModeSwitch()
				if t.cfg.SelectLanguageFromPickerFn != nil {
					if optBounds, ok := t.cfg.SelectLanguageFromPickerFn(targetLang); ok {
						if err := t.tapKey(optBounds, "Lang:"+string(targetLang), 130, 62); err != nil {
							return err
						}
						t.settleAfterModeSwitch()
					}
				}
			}

			live, sErr := t.snapshotFn()
			if sErr != nil {
				curLang = targetLang
				shiftActive = false
				_, _ = getPageSnap(curLang, PagePrime)
				return nil
			}
			holder = live.Holder
			cache[pageCacheKey{lang: live.Lang, page: live.Page}] = live
			curLang = live.Lang
			curPage = live.Page
			shiftActive = live.ShiftActive
			if curLang == targetLang && curPage == PagePrime {
				needShiftRecheck = false
				return nil
			}
		}
		return fmt.Errorf("failed to switch Gboard language to %s after 3 physical language-switch attempts", targetLang)
	}

	switchToSym1 := func() error {
		if curPage == PageSym1 {
			return nil
		}
		if curPage == PagePrime {
			curSnap, _ := getPageSnap(curLang, PagePrime)
			b, rErr := roleRect(curSnap, RoleSymbol)
			if rErr != nil {
				return rErr
			}
			if err := t.tapKey(b, "?123", 130, 60); err != nil {
				return err
			}
			t.settleAfterModeSwitch()
			curPage = PageSym1
			shiftActive = false
			_, _ = getPageSnap(curLang, PageSym1)
			return nil
		}
		curSnap, _ := getPageSnap(curLang, PageSym2)
		b, rErr := roleRect(curSnap, RoleMoreSymbols)
		if rErr != nil {
			return rErr
		}
		if err := t.tapKey(b, "?123", 130, 60); err != nil {
			return err
		}
		t.settleAfterModeSwitch()
		curPage = PageSym1
		_, _ = getPageSnap(curLang, PageSym1)
		return nil
	}

	switchToSym2 := func() error {
		if curPage == PageSym2 {
			return nil
		}
		if err := switchToSym1(); err != nil {
			return err
		}
		curSnap, _ := getPageSnap(curLang, PageSym1)
		b, rErr := roleRect(curSnap, RoleMoreSymbols)
		if rErr != nil {
			return rErr
		}
		if err := t.tapKey(b, `=\<`, 130, 60); err != nil {
			return err
		}
		t.settleAfterModeSwitch()
		curPage = PageSym2
		_, _ = getPageSnap(curLang, PageSym2)
		return nil
	}

	ensureShift := func(wantUpper bool, recheckLive bool) error {
		if recheckLive {
			t.settleShortShift()
			if live, sErr := t.snapshotFn(); sErr == nil && live.Page == PagePrime && live.Lang == curLang {
				shiftActive = live.ShiftActive
			}
		}
		if shiftActive == wantUpper {
			return nil
		}
		curSnap, _ := getPageSnap(curLang, PagePrime)
		b, rErr := roleRect(curSnap, RoleShift)
		if rErr != nil {
			return rErr
		}
		if err := t.tapKey(b, "Shift", 115, 58); err != nil {
			return err
		}
		t.settleShortShift()
		shiftActive = wantUpper
		return nil
	}

	for _, ks := range items {
		if ks.Char == "" {
			continue
		}
		r, _ := utf8.DecodeRuneInString(ks.Char)
		if r == utf8.RuneError {
			return fmt.Errorf("invalid UTF-8 rune in keystroke %q", ks.Char)
		}

		switch {
		case r == ' ':
			if err := switchToPrime(); err != nil {
				return err
			}
			curSnap, _ := getPageSnap(curLang, PagePrime)
			b, rErr := roleRect(curSnap, RoleSpace)
			if rErr != nil {
				return rErr
			}
			if err := t.tapKey(b, "Space", ks.DelayBeforeMs, ks.HoldMs); err != nil {
				return err
			}
			if prevRune == '.' || prevRune == '!' || prevRune == '?' {
				needShiftRecheck = true
			}

		case r == '\n' || r == '\r':
			curSnap, _ := getPageSnap(curLang, curPage)
			b, rErr := roleRect(curSnap, RoleEnter)
			if rErr != nil {
				return rErr
			}
			if err := t.tapKey(b, "Enter", ks.DelayBeforeMs, ks.HoldMs); err != nil {
				return err
			}
			needShiftRecheck = true

		case r == 'ъ' || r == 'Ъ':
			if err := switchToLang(LangRU); err != nil {
				return err
			}
			wantUpper := r == 'Ъ'
			if err := ensureShift(wantUpper, needShiftRecheck); err != nil {
				return err
			}
			needShiftRecheck = false
			ruSnap, _ := getPageSnap(LangRU, PagePrime)
			softSignBounds, ok := ruSnap.LetterKeys['ь']
			if !ok {
				softSignBounds = BuildCalibratedSnapshot(holder, LangRU, PagePrime, false).LetterKeys['ь']
			}
			if err := t.longPressKeyInPlace(softSignBounds, string(r), ks.DelayBeforeMs, 435); err != nil {
				return err
			}
			if shiftActive {
				shiftActive = false
			}

		case r == 'ё' || r == 'Ё':
			if err := switchToLang(LangRU); err != nil {
				return err
			}
			wantUpper := r == 'Ё'
			if err := ensureShift(wantUpper, needShiftRecheck); err != nil {
				return err
			}
			needShiftRecheck = false
			ruSnap, _ := getPageSnap(LangRU, PagePrime)
			yeBounds, ok := ruSnap.LetterKeys['е']
			if !ok {
				yeBounds = BuildCalibratedSnapshot(holder, LangRU, PagePrime, false).LetterKeys['е']
			}
			slideDx := float64(yeBounds.Width()) * 0.80
			slideDy := -float64(yeBounds.Height()) * 0.78
			if err := t.longPressAndSlidePopup(yeBounds, string(r), slideDx, slideDy, ks.DelayBeforeMs); err != nil {
				return err
			}
			if shiftActive {
				shiftActive = false
			}

		case r == '№':
			if err := switchToSym1(); err != nil {
				return err
			}
			symSnap, _ := getPageSnap(curLang, PageSym1)
			hashBounds, ok := symSnap.DirectKeys['#']
			if !ok {
				hashBounds = BuildCalibratedSnapshot(holder, curLang, PageSym1, false).DirectKeys['#']
			}
			if err := t.longPressKeyInPlace(hashBounds, "№", ks.DelayBeforeMs, 435); err != nil {
				return err
			}

		case isLatinLetter(r) || isCyrillicRune(r):
			targetLang := LangEN
			if isCyrillicRune(r) {
				targetLang = LangRU
			}
			if err := switchToLang(targetLang); err != nil {
				return err
			}
			wantUpper := unicode.IsUpper(r)
			if err := ensureShift(wantUpper, needShiftRecheck); err != nil {
				return err
			}
			needShiftRecheck = false

			lower := unicode.ToLower(r)
			curSnap, _ := getPageSnap(curLang, PagePrime)
			b, ok := curSnap.LetterKeys[lower]
			if !ok {
				b, ok = BuildCalibratedSnapshot(holder, curLang, PagePrime, false).LetterKeys[lower]
			}
			if !ok {
				return fmt.Errorf("letter %q missing on Gboard %s layout", string(r), curLang)
			}
			if err := t.tapKey(b, string(r), ks.DelayBeforeMs, ks.HoldMs); err != nil {
				return err
			}
			if shiftActive {
				shiftActive = false
			}

		default:
			needShiftRecheck = false
			curSnap, _ := getPageSnap(curLang, curPage)
			if b, ok := curSnap.DirectKeys[r]; ok {
				if err := t.tapKey(b, string(r), ks.DelayBeforeMs, ks.HoldMs); err != nil {
					return err
				}
				break
			}

			sym1Cal := BuildCalibratedSnapshot(holder, curLang, PageSym1, false)
			if _, inSym1 := sym1Cal.DirectKeys[r]; inSym1 {
				if err := switchToSym1(); err != nil {
					return err
				}
				sym1Snap, _ := getPageSnap(curLang, PageSym1)
				b, ok := sym1Snap.DirectKeys[r]
				if !ok {
					b = sym1Cal.DirectKeys[r]
				}
				if err := t.tapKey(b, string(r), ks.DelayBeforeMs, ks.HoldMs); err != nil {
					return err
				}
				break
			}

			sym2Cal := BuildCalibratedSnapshot(holder, curLang, PageSym2, false)
			if _, inSym2 := sym2Cal.DirectKeys[r]; inSym2 {
				if err := switchToSym2(); err != nil {
					return err
				}
				sym2Snap, _ := getPageSnap(curLang, PageSym2)
				b, ok := sym2Snap.DirectKeys[r]
				if !ok {
					b = sym2Cal.DirectKeys[r]
				}
				if err := t.tapKey(b, string(r), ks.DelayBeforeMs, ks.HoldMs); err != nil {
					return err
				}
				break
			}

			altLang := LangRU
			if curLang == LangRU {
				altLang = LangEN
			}
			altSym1 := BuildCalibratedSnapshot(holder, altLang, PageSym1, false)
			if _, inAlt1 := altSym1.DirectKeys[r]; inAlt1 {
				if err := switchToLang(altLang); err != nil {
					return err
				}
				if err := switchToSym1(); err != nil {
					return err
				}
				symSnap, _ := getPageSnap(curLang, PageSym1)
				b, ok := symSnap.DirectKeys[r]
				if !ok {
					b = altSym1.DirectKeys[r]
				}
				if err := t.tapKey(b, string(r), ks.DelayBeforeMs, ks.HoldMs); err != nil {
					return err
				}
				break
			}
			altSym2 := BuildCalibratedSnapshot(holder, altLang, PageSym2, false)
			if _, inAlt2 := altSym2.DirectKeys[r]; inAlt2 {
				if err := switchToLang(altLang); err != nil {
					return err
				}
				if err := switchToSym2(); err != nil {
					return err
				}
				symSnap, _ := getPageSnap(curLang, PageSym2)
				b, ok := symSnap.DirectKeys[r]
				if !ok {
					b = altSym2.DirectKeys[r]
				}
				if err := t.tapKey(b, string(r), ks.DelayBeforeMs, ks.HoldMs); err != nil {
					return err
				}
				break
			}

			return fmt.Errorf(
				"character %q (U+%04X) is not on Gboard EN/RU layouts (strict /dev/uinput mode forbids input text and clipboard)",
				string(r),
				r,
			)
		}
		prevRune = r
		typedCount++
	}
	return nil
}
