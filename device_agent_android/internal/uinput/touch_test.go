package uinput

import (
	"bytes"
	"encoding/binary"
	"testing"
	"time"
)

func decodeEvents(t *testing.T, raw []byte) []InputEvent {
	t.Helper()
	if len(raw)%24 != 0 {
		t.Fatalf("expected multiple of 24 bytes for struct input_event, got %d", len(raw))
	}
	count := len(raw) / 24
	out := make([]InputEvent, count)
	r := bytes.NewReader(raw)
	for i := 0; i < count; i++ {
		if err := binary.Read(r, binary.LittleEndian, &out[i]); err != nil {
			t.Fatalf("binary.Read failed at %d: %v", i, err)
		}
	}
	return out
}

func TestBuildMultiTouchSequence_Pixel10BezierAndRelease(t *testing.T) {
	// Google Pixel 10 Pro XL screen: 1344 x 2992
	points := []TouchPoint{
		{TOffsetMs: 0, X: 672.4, Y: 2400.2, Pressure: 0.48, TouchMajor: 12.0},
		{TOffsetMs: 28, X: 685.1, Y: 1950.0, Pressure: 0.82, TouchMajor: 15.0},
		{TOffsetMs: 65, X: 670.0, Y: 1420.0, Pressure: 0.0, TouchMajor: 0.0},
	}

	batches, delays, err := BuildMultiTouchSequence(points, 1344, 2992, 777, time.Unix(1797777600, 0))
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(batches) != 3 {
		t.Fatalf("expected 3 batches (down, move, release), got %d", len(batches))
	}
	if delays[0] != 0 || delays[1] != 28*time.Millisecond || delays[2] != 37*time.Millisecond {
		t.Fatalf("unexpected delays: %v", delays)
	}

	downEvents := decodeEvents(t, batches[0])
	// Slot(0), TrackingID(777), X(672), Y(2400), Pressure(480), TouchMajor(12), BtnTouch(1), SynReport(0)
	if len(downEvents) != 8 {
		t.Fatalf("expected 8 events in touch down packet, got %d", len(downEvents))
	}
	if downEvents[1].Code != AbsMtTrackingID || downEvents[1].Value != 777 {
		t.Fatalf("expected tracking ID 777, got %+v", downEvents[1])
	}
	if downEvents[2].Code != AbsMtPositionX || downEvents[2].Value != 672 {
		t.Fatalf("expected X=672, got %+v", downEvents[2])
	}
	if downEvents[6].Type != EvKey || downEvents[6].Code != BtnTouch || downEvents[6].Value != 1 {
		t.Fatalf("expected BTN_TOUCH=1, got %+v", downEvents[6])
	}

	upEvents := decodeEvents(t, batches[2])
	// Slot(0), TrackingID(-1), BtnTouch(0), SynReport(0)
	if len(upEvents) != 4 {
		t.Fatalf("expected 4 events in release packet, got %d", len(upEvents))
	}
	if upEvents[1].Code != AbsMtTrackingID || upEvents[1].Value != -1 {
		t.Fatalf("expected tracking ID -1 on finger lift, got %+v", upEvents[1])
	}
	if upEvents[2].Code != BtnTouch || upEvents[2].Value != 0 {
		t.Fatalf("expected BTN_TOUCH=0 on lift, got %+v", upEvents[2])
	}
}
