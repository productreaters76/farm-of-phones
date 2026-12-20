package pfdp

import (
	"encoding/binary"
	"testing"
)

func TestEncodePfvfFrame_17ByteHeaderExactMatch(t *testing.T) {
	nal := []byte{0x00, 0x00, 0x00, 0x01, 0x67, 0x42, 0x00, 0x1f}
	ts := uint64(1797777600555)
	frame, err := EncodePfvfFrame(CodecH264, 1080, 2424, ts, nal)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(frame) != 17+len(nal) {
		t.Fatalf("expected length %d, got %d", 17+len(nal), len(frame))
	}
	if string(frame[0:4]) != "PFVF" {
		t.Fatalf("bad magic: %q", string(frame[0:4]))
	}
	if frame[4] != CodecH264 {
		t.Fatalf("expected codec 0x02, got 0x%x", frame[4])
	}
	if binary.BigEndian.Uint16(frame[5:7]) != 1080 || binary.BigEndian.Uint16(frame[7:9]) != 2424 {
		t.Fatalf("bad dimensions in PFVF header")
	}
	if binary.BigEndian.Uint64(frame[9:17]) != ts {
		t.Fatalf("bad timestamp in PFVF header")
	}
}
