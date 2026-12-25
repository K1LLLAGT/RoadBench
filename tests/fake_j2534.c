/* A stand-in for the Mongoose driver, for tests. Same 32-bit ABI, no hardware.
 * FAKE_MODE: "", novolt, noack (no module on the bus; loose is the same at 0 V), silent, lost, pending, crash, pushy (late and echoed messages). */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef struct { uint32_t proto, rx, tx, ts, size, extra; uint8_t data[4128]; } Msg;
static Msg queue[64];
static int head, tail, filters, is_open;
static char err[80];

static int is(const char *m) { const char *e = getenv("FAKE_MODE"); return e && !strcmp(e, m); }
static int32_t fail(int32_t c, const char *t) { snprintf(err, sizeof err, "%s", t); return c; }

static void put(uint32_t id, uint32_t rx, const void *d, uint32_t n)
{
	Msg *m = &queue[tail++ % 64];
	memset(m, 0, sizeof *m);
	m->proto = 6; m->rx = rx; m->size = 4 + n;
	m->data[2] = id >> 8; m->data[3] = id;
	memcpy(m->data + 4, d, n);
}

int32_t PassThruOpen(void *name, uint32_t *dev)
{
	if (is_open) return fail(0x0E, "device already open");
	if (is("novolt")) return fail(7, "no voltage on the vehicle connector");
	printf("driver chatter on stdout\n"); fflush(stdout);
	(void)name; *dev = 1; is_open = 1; return 0;
}
int32_t PassThruClose(uint32_t dev) { (void)dev; is_open = 0; return 0; }
int32_t PassThruConnect(uint32_t dev, uint32_t proto, uint32_t flags, uint32_t baud, uint32_t *ch)
{
	if (dev != 1 || proto != 6 || flags || baud != 500000) return fail(3, "unexpected connect");
	*ch = 7; return 0;
}
int32_t PassThruDisconnect(uint32_t ch) { (void)ch; return 0; }
int32_t PassThruStartMsgFilter(uint32_t ch, uint32_t type, Msg *mask, Msg *pat, Msg *fc, uint32_t *id)
{
	if (ch != 7 || type != 3 || mask->size != 4 || memcmp(mask->data, "\xff\xff\xff\xff", 4) ||
	    pat->data[2] != 7 || pat->data[3] != fc->data[3] + 8 || fc->tx != 0x40)
		return fail(0x0A, "bad filter");
	*id = ++filters; return 0;
}
int32_t PassThruReadMsgs(uint32_t ch, Msg *m, uint32_t *n, uint32_t ms)
{
	(void)ch; *n = 0;
	if (head == tail) { usleep(ms * 1000); return 0x10; }
	*m = queue[head++ % 64]; *n = 1; return 0;
}
int32_t PassThruWriteMsgs(uint32_t ch, Msg *m, uint32_t *n, uint32_t ms)
{
	(void)ch; (void)ms;
	uint32_t id = m->data[2] << 8 | m->data[3];
	const uint8_t *q = m->data + 4;
	if (filters < 8 || m->proto != 6 || m->tx != 0x40) return fail(0x17, "bad request");
	if (id != 0x7DF && id != 0x7E0) return fail(0x0A, "bad id");
	if (is("noack") || is("loose")) { *n = 0; return fail(9, "only sent 0 of 1 (device code 0x118)"); }
	put(id, 9, "", 0); /* the driver reports each send */
	if (is("silent")) return 0;
	if (is("crash") && q[0] == 3) abort();
	if (q[0] == 1 && q[1] == 0) put(0x7E8, 0, "\x41\x00\x08\x18\x00\x00", 6);
	else if (q[0] == 1 && q[1] == 5) put(0x7E8, 0, "\x41\x05\x7b", 3);
	else if (q[0] == 1 && q[1] == 0x0C) put(0x7E8, 0, "\x41\x0c\x1a\xf8", 4);
	else if (q[0] == 1 && q[1] == 0x0D) put(0x7E8, 0, "\x41\x0d\x00", 3);
	else if (q[0] == 1 && q[1] == 1) put(0x7E8, 0, "\x41\x01\x81\x07\x65\x00", 6);
	else if (q[0] == 3) {
		if (is("pending")) for (int i = 0; i < 3; i++) put(0x7E8, 0, "\x7f\x03\x78", 3);
		put(0x7E8, 0, "\x43\x01\x01\x71", 4);
		put(0x7E9, 0, "\x43\x00", 2);
	} else if (q[0] == 7) put(0x7E8, 0, "\x47\x00", 2);
	else if (q[0] == 9 && q[1] == 2) {
		put(0x7E8, 2, "", 0); /* a long reply has started */
		if (!is("lost")) put(0x7E8, 0, "\x49\x02\x01" "1RBSA00008S000001", 20);
	}
	if (is("pushy")) put(0x7E8, 9, "\x43\x01\x99\x99", 4);
	return 0;
}
int32_t PassThruReadVersion(uint32_t dev, char *a, char *b, char *c)
{ (void)dev; strcpy(a, "1.2.3"); strcpy(b, "fake"); strcpy(c, "04.04"); return 0; }
int32_t PassThruGetLastError(char *t) { strcpy(t, err); return 0; }
int32_t PassThruIoctl(uint32_t ch, uint32_t id, void *in, void *out)
{ (void)ch; (void)in; if (id != 3) return 1; *(uint32_t *)out = is("loose") ? 0 : 12640; return 0; }
