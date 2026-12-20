// Package uinput implements Linux kernel /dev/uinput Multi-Touch Protocol Type B
// touch injection for rooted Android devices (KernelSU-Next), avoiding detectable
// `adb shell input` and AccessibilityService hooks.
package uinput

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"io"
	"math"
	"os"
	"syscall"
	"time"
	"unsafe"
)

const (
	EvSyn uint16 = 0x00
	EvKey uint16 = 0x01
	EvAbs uint16 = 0x03

	SynReport uint16 = 0x00
	BtnTouch  uint16 = 0x14a

	AbsMtSlot        uint16 = 0x2f
	AbsMtTouchMajor  uint16 = 0x30
	AbsMtPositionX   uint16 = 0x35
	AbsMtPositionY   uint16 = 0x36
	AbsMtTrackingID  uint16 = 0x39
	AbsMtPressure    uint16 = 0x3a
	InputPropDirect  uintptr = 0x01

	uiSetEvBit   uintptr = 0x40045564
	uiSetKeyBit  uintptr = 0x40045565
	uiSetAbsBit  uintptr = 0x40045567
	uiSetPropBit uintptr = 0x4004556e
	uiDevCreate  uintptr = 0x5501
	uiDevDestroy uintptr = 0x5502
	uiDevSetup   uintptr = 0x405c5503
	uiAbsSetup   uintptr = 0x401c5504
)

// InputEvent matches 64-bit Linux kernel `struct input_event` (24 bytes on arm64/amd64).
type InputEvent struct {
	Sec   int64
	Usec  int64
	Type  uint16
	Code  uint16
	Value int32
}

// TouchPoint mirrors PFDP/1.0 biometric TouchPoint.
type TouchPoint struct {
	TOffsetMs  int     `json:"t_offset_ms"`
	X          float64 `json:"x"`
	Y          float64 `json:"y"`
	Pressure   float64 `json:"pressure"`
	TouchMajor float64 `json:"touch_major"`
}

type inputID struct {
	Bustype uint16
	Vendor  uint16
	Product uint16
	Version uint16
}

type uinputSetup struct {
	ID           inputID
	Name         [80]byte
	FfEffectsMax uint32
}

type inputAbsinfo struct {
	Value      int32
	Minimum    int32
	Maximum    int32
	Fuzz       int32
	Flat       int32
	Resolution int32
}

type uinputAbsSetup struct {
	Code    uint16
	Padding uint16
	Absinfo inputAbsinfo
}

// EncodeEvent serializes a single 24-byte Linux struct input_event in little-endian order.
func EncodeEvent(ts time.Time, evType, code uint16, value int32) []byte {
	ev := InputEvent{
		Sec:   ts.Unix(),
		Usec:  int64(ts.Nanosecond() / 1000),
		Type:  evType,
		Code:  code,
		Value: value,
	}
	buf := bytes.NewBuffer(make([]byte, 0, 24))
	_ = binary.Write(buf, binary.LittleEndian, &ev)
	return buf.Bytes()
}

func clampInt32(val float64, minVal, maxVal int32) int32 {
	rounded := int32(math.Round(val))
	if rounded < minVal {
		return minVal
	}
	if rounded > maxVal {
		return maxVal
	}
	return rounded
}

// BuildMultiTouchSequence converts a PFDP/1.0 biometric touch trajectory (Gaussian tap or Bezier swipe)
// into timed batches of Linux Multi-Touch Protocol Type B `struct input_event` packets.
func BuildMultiTouchSequence(
	points []TouchPoint,
	screenW, screenH int32,
	trackingID int32,
	baseTime time.Time,
) ([][]byte, []time.Duration, error) {
	if len(points) == 0 {
		return nil, nil, fmt.Errorf("touch path points cannot be empty")
	}
	if screenW <= 0 || screenH <= 0 {
		return nil, nil, fmt.Errorf("invalid screen dimensions: %dx%d", screenW, screenH)
	}

	batches := make([][]byte, 0, len(points)+1)
	delays := make([]time.Duration, 0, len(points)+1)
	prevOffset := points[0].TOffsetMs

	for idx, pt := range points {
		dtMs := pt.TOffsetMs - prevOffset
		if dtMs < 0 {
			dtMs = 0
		}
		prevOffset = pt.TOffsetMs
		ts := baseTime.Add(time.Duration(pt.TOffsetMs) * time.Millisecond)

		x := clampInt32(pt.X, 0, screenW-1)
		y := clampInt32(pt.Y, 0, screenH-1)
		pressure := clampInt32(pt.Pressure*1000.0, 0, 1000)
		major := clampInt32(pt.TouchMajor, 1, 64)

		isRelease := idx == len(points)-1 && len(points) > 1 && pt.Pressure <= 0.001
		pkt := bytes.NewBuffer(make([]byte, 0, 24*8))

		pkt.Write(EncodeEvent(ts, EvAbs, AbsMtSlot, 0))
		if idx == 0 {
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtTrackingID, trackingID))
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtPositionX, x))
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtPositionY, y))
			if pressure == 0 {
				pressure = 650
			}
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtPressure, pressure))
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtTouchMajor, major))
			pkt.Write(EncodeEvent(ts, EvKey, BtnTouch, 1))
			pkt.Write(EncodeEvent(ts, EvSyn, SynReport, 0))
		} else if isRelease {
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtTrackingID, -1))
			pkt.Write(EncodeEvent(ts, EvKey, BtnTouch, 0))
			pkt.Write(EncodeEvent(ts, EvSyn, SynReport, 0))
		} else {
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtPositionX, x))
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtPositionY, y))
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtPressure, pressure))
			pkt.Write(EncodeEvent(ts, EvAbs, AbsMtTouchMajor, major))
			pkt.Write(EncodeEvent(ts, EvSyn, SynReport, 0))
		}

		batches = append(batches, pkt.Bytes())
		delays = append(delays, time.Duration(dtMs)*time.Millisecond)
	}

	// Ensure finger lift if last point did not carry zero pressure
	lastPt := points[len(points)-1]
	if !(len(points) > 1 && lastPt.Pressure <= 0.001) {
		liftTs := baseTime.Add(time.Duration(lastPt.TOffsetMs+12) * time.Millisecond)
		lift := bytes.NewBuffer(make([]byte, 0, 24*4))
		lift.Write(EncodeEvent(liftTs, EvAbs, AbsMtSlot, 0))
		lift.Write(EncodeEvent(liftTs, EvAbs, AbsMtTrackingID, -1))
		lift.Write(EncodeEvent(liftTs, EvKey, BtnTouch, 0))
		lift.Write(EncodeEvent(liftTs, EvSyn, SynReport, 0))
		batches = append(batches, lift.Bytes())
		delays = append(delays, 12*time.Millisecond)
	}

	return batches, delays, nil
}

// ReplayToWriter writes timed Multi-Touch Type B packets into an open /dev/uinput fd or test buffer.
func ReplayToWriter(
	w io.Writer,
	points []TouchPoint,
	screenW, screenH int32,
	trackingID int32,
	realtime bool,
) error {
	batches, delays, err := BuildMultiTouchSequence(points, screenW, screenH, trackingID, time.Now())
	if err != nil {
		return err
	}
	for i, batch := range batches {
		if realtime && delays[i] > 0 {
			time.Sleep(delays[i])
		}
		if _, err := w.Write(batch); err != nil {
			return err
		}
	}
	return nil
}

// KernelTouchDevice wraps a live `/dev/uinput` capacitive touchscreen registered in Android's Linux kernel.
type KernelTouchDevice struct {
	file    *os.File
	screenW int32
	screenH int32
	nextID  int32
}

func ioctlVal(fd uintptr, req uintptr, val uintptr) error {
	_, _, errno := syscall.Syscall(syscall.SYS_IOCTL, fd, req, val)
	if errno != 0 {
		return errno
	}
	return nil
}

// OpenKernelTouchDevice registers a virtual direct capacitive touchscreen on `/dev/uinput`.
func OpenKernelTouchDevice(uinputPath string, screenW, screenH int32) (*KernelTouchDevice, error) {
	f, err := os.OpenFile(uinputPath, os.O_WRONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, fmt.Errorf("open %s: %w", uinputPath, err)
	}
	fd := f.Fd()

	for _, call := range []struct {
		req uintptr
		arg uintptr
	}{
		{uiSetEvBit, uintptr(EvKey)},
		{uiSetEvBit, uintptr(EvAbs)},
		{uiSetEvBit, uintptr(EvSyn)},
		{uiSetKeyBit, uintptr(BtnTouch)},
		{uiSetAbsBit, uintptr(AbsMtSlot)},
		{uiSetAbsBit, uintptr(AbsMtTrackingID)},
		{uiSetAbsBit, uintptr(AbsMtPositionX)},
		{uiSetAbsBit, uintptr(AbsMtPositionY)},
		{uiSetAbsBit, uintptr(AbsMtPressure)},
		{uiSetAbsBit, uintptr(AbsMtTouchMajor)},
		{uiSetPropBit, InputPropDirect},
	} {
		if err := ioctlVal(fd, call.req, call.arg); err != nil {
			_ = f.Close()
			return nil, fmt.Errorf("uinput ioctl bit setup failed: %w", err)
		}
	}

	axes := []uinputAbsSetup{
		{Code: AbsMtSlot, Absinfo: inputAbsinfo{Minimum: 0, Maximum: 9}},
		{Code: AbsMtTrackingID, Absinfo: inputAbsinfo{Minimum: 0, Maximum: 65535}},
		{Code: AbsMtPositionX, Absinfo: inputAbsinfo{Minimum: 0, Maximum: screenW - 1}},
		{Code: AbsMtPositionY, Absinfo: inputAbsinfo{Minimum: 0, Maximum: screenH - 1}},
		{Code: AbsMtPressure, Absinfo: inputAbsinfo{Minimum: 0, Maximum: 1000}},
		{Code: AbsMtTouchMajor, Absinfo: inputAbsinfo{Minimum: 0, Maximum: 64}},
	}
	for i := range axes {
		if err := ioctlVal(fd, uiAbsSetup, uintptr(unsafe.Pointer(&axes[i]))); err != nil {
			_ = f.Close()
			return nil, fmt.Errorf("UI_ABS_SETUP code 0x%x: %w", axes[i].Code, err)
		}
	}

	var setup uinputSetup
	setup.ID = inputID{Bustype: 0x18, Vendor: 0x18d1, Product: 0x4ee7, Version: 1}
	copy(setup.Name[:], "synaptics_dsx_i2c_pf")
	if err := ioctlVal(fd, uiDevSetup, uintptr(unsafe.Pointer(&setup))); err != nil {
		_ = f.Close()
		return nil, fmt.Errorf("UI_DEV_SETUP: %w", err)
	}
	if err := ioctlVal(fd, uiDevCreate, 0); err != nil {
		_ = f.Close()
		return nil, fmt.Errorf("UI_DEV_CREATE: %w", err)
	}
	time.Sleep(35 * time.Millisecond)

	return &KernelTouchDevice{
		file:    f,
		screenW: screenW,
		screenH: screenH,
		nextID:  100,
	}, nil
}

func (d *KernelTouchDevice) InjectTrajectory(points []TouchPoint) error {
	d.nextID++
	if d.nextID > 60000 {
		d.nextID = 100
	}
	return ReplayToWriter(d.file, points, d.screenW, d.screenH, d.nextID, true)
}

func (d *KernelTouchDevice) Close() error {
	if d.file == nil {
		return nil
	}
	_ = ioctlVal(d.file.Fd(), uiDevDestroy, 0)
	err := d.file.Close()
	d.file = nil
	return err
}
