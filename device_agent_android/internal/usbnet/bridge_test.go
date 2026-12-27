package usbnet

import (
	"bytes"
	"net"
	"testing"
)

func TestBuildDhcpv4ReplyOfferAndAck(t *testing.T) {
	req := make([]byte, 250)
	req[0] = 1 // BOOTREQUEST
	req[1] = 1 // Ethernet
	req[2] = 6 // MAC len
	copy(req[4:8], []byte{0x12, 0x34, 0x56, 0x78})
	copy(req[28:34], []byte{0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff})
	copy(req[236:240], []byte{0x63, 0x82, 0x53, 0x63})
	// Option 53 = 1 (DHCPDISCOVER), End = 255
	req[240] = 53
	req[241] = 1
	req[242] = 1
	req[243] = 255

	srv := net.ParseIP("10.254.200.1")
	cli := net.ParseIP("10.254.200.2")
	msk := net.IPv4(255, 255, 255, 0)

	offer, ok := BuildDhcpv4Reply(req, srv, cli, msk)
	if !ok {
		t.Fatalf("expected DHCPOFFER reply")
	}
	if offer[0] != 2 {
		t.Fatalf("op = %d, want 2 (BOOTREPLY)", offer[0])
	}
	if !bytes.Equal(offer[16:20], []byte{10, 254, 200, 2}) {
		t.Fatalf("yiaddr = %v, want 10.254.200.2", offer[16:20])
	}
	if offer[242] != 2 {
		t.Fatalf("dhcp option 53 = %d, want 2 (DHCPOFFER)", offer[242])
	}

	// Switch request to DHCPREQUEST (3) -> expect DHCPACK (5)
	req[242] = 3
	ack, ok := BuildDhcpv4Reply(req, srv, cli, msk)
	if !ok || ack[242] != 5 {
		t.Fatalf("expected DHCPACK (5), got ok=%v type=%d", ok, ack[242])
	}
}
