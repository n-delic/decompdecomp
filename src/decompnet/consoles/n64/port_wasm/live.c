/* PORT_LIVE=port: the game played in a browser. PORT_WINDOW=1: in a window of its own instead, through SDL3
 * (window/sdl.c), with the browser view as the fallback where SDL3 can't open (and PORT_LIVE is set). An exported
 * app's game, opened with no ROM named, takes its settings from beside it (port_live_app) and asks for the ROM in its
 * window (port_live_rom).
 *
 * PORT_LIVE=port: the game played in a browser. The host serves http://127.0.0.1:port/ (this machine only): a page
 * that shows each frame as the game shows it and sends the keyboard to the first controller.
 *
 * Keys: arrows steer (the stick and the d-pad), X is A, Z (or C) is B, Enter is Start, Space is Z, Q and W are L and
 * R, I/J/K/L are the C buttons. A gamepad works too (the browser's standard layout: the left stick steers, the right
 * stick is the C buttons, the triggers Z), and the page can go full screen. The page's Sound button plays the game's sound (audio.c) as it's made. No dependency:
 * plain sockets (Winsock on Windows) and a page that draws the frames on a canvas and plays the sound through Web
 * Audio. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef _WIN32
#include <sys/stat.h>
#endif

#include <pthread.h>
#ifdef _WIN32 /* Winsock: the same calls, with sockets of their own type and a start-up */
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
typedef SOCKET sock_t;
#define sock_read(fd, b, n) recv(fd, b, (int)(n), 0)
#define sock_write(fd, b, n) send(fd, b, (int)(n), 0)
#define sock_close closesocket
#define sock_bad(fd) ((fd) == INVALID_SOCKET)
static void sleep_ms(int ms) { Sleep((DWORD)ms); }
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>
typedef int sock_t;
#define sock_read(fd, b, n) read(fd, b, n)
#define sock_write(fd, b, n) write(fd, b, n)
#define sock_close close
#define sock_bad(fd) ((fd) < 0)
static void sleep_ms(int ms) { usleep((useconds_t)ms * 1000); }
#endif

static pthread_mutex_t live_lock = PTHREAD_MUTEX_INITIALIZER;
static uint8_t *frame; /* 8 bytes (width, height, little-endian u32) then RGB */
static size_t frame_size;
static int window; /* PORT_WINDOW: window/sdl.c has the calls below */
int port_sdl_start(void);
const char *port_sdl_rom(void);
void port_sdl_pump(void);
void port_sdl_tick(void);
void port_sdl_frame(const uint8_t *rgb, int w, int h);
int port_sdl_input(uint16_t *buttons, int8_t *x, int8_t *y);
int port_sdl_pad(int i, uint16_t *buttons, int8_t *x, int8_t *y);
int port_sdl_rumble_ok(int ch);
void port_sdl_rumble(int ch, int on);
void port_sdl_audio(const int16_t *lr, int frames, int hz);
static unsigned long frame_number;
static uint16_t live_buttons;
static int8_t live_x, live_y;
static int active;
/* PORT_LOCKSTEP (with PORT_VTIME): the host parks before every retrace until the viewer lets it go on (POST /gate?to=N
   allows retraces up to N), and the RAM it holds there is served at GET /ram?vi=N, so the side-by-side viewer
   (port/wasm/side_by_side.py) can run the port and the console one retrace at a time and compare them. */
static int lockstep;
static unsigned long gate_to, parked_at;
static const uint8_t *gate_ram; /* RDRAM, given by the host at each park */
/* the sound: the last few seconds of 16-bit stereo, numbered by frame, which the page fetches as it plays */
#define RING (1 << 17)
static int16_t ring[RING * 2];
static unsigned long long ring_end; /* frames written so far */
static uint32_t ring_hz = 22050;
__attribute__((weak)) unsigned long port_vi_now(void) { return 0; }
__attribute__((weak)) int port_input_recording_state(void) { return 0; }
__attribute__((weak)) void port_pad_now(uint16_t *b, int8_t *x, int8_t *y) {
    if (b) *b = 0; if (x) *x = 0; if (y) *y = 0;
}
__attribute__((weak)) unsigned long port_fast_forward_target(void) { return 0; }
__attribute__((weak)) const char *port_input_script_text(void) { return ""; }

static const char page[] =
    "<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width'>"
    "<title>Port</title><style>html,body{margin:0;height:100%;background:#111;color:#bbb;font:13px system-ui}"
    "canvas#c{display:block;margin:8px auto 6px;width:min(96vw,calc((100vh - 168px)*4/3));image-rendering:pixelated;"
    "background:#000}canvas#c:fullscreen{width:auto;height:100vh;margin:auto;object-fit:contain}"
    "canvas#ddr{display:block;margin:4px auto;width:min(96vw,760px);height:84px;background:#0a0d14;border:1px solid #263042;border-radius:8px}"
    "p{text-align:center;margin:3px}</style></head><body><canvas id=c width=320 height=240></canvas>"
    "<canvas id=ddr width=760 height=84></canvas>"
    "<p>Arrows steer &middot; X: A &middot; Z: B &middot; Enter: Start &middot; Space: Z &middot; Q/W: L/R &middot; "
    "I/J/K/L: C buttons &middot; or a gamepad &middot; <button id=snd>Sound on</button> <button id=fs>Full screen</button> <button id=ddrBtn>Hide inputs</button></p>"
    "<p id=rec style='color:#ff6b6b;font-weight:600;display:none'></p><p id=s></p><script>\n"
    "const c=document.getElementById('c'),g=c.getContext('2d'),s=document.getElementById('s');let last=-1,shown=0,t0=performance.now();\n"
    "const keys={ArrowUp:0x0800,ArrowDown:0x0400,ArrowLeft:0x0200,ArrowRight:0x0100,KeyX:0x8000,KeyZ:0x4000,KeyC:0x4000,"
    "Enter:0x1000,Space:0x2000,KeyQ:0x0020,KeyW:0x0010,KeyI:0x0008,KeyK:0x0004,KeyJ:0x0002,KeyL:0x0001};\n"
    /* a gamepad in the browser's standard layout: A and X are A, B and Y are B, Start, the shoulders L and R, the
       triggers Z, the d-pad, the left stick, the right stick as the C buttons */
    "const pad={0:0x8000,2:0x4000,1:0x4000,3:0x4000,9:0x1000,4:0x0020,5:0x0010,6:0x2000,7:0x2000,12:0x0800,13:0x0400,14:0x0200,15:0x0100};\n"
    "let down=new Set(),sent='';function send(){let b=0;for(const k of down)b|=keys[k];"
    "let x=(down.has('ArrowRight')?80:0)-(down.has('ArrowLeft')?80:0),y=(down.has('ArrowUp')?80:0)-(down.has('ArrowDown')?80:0);"
    "for(const gp of (navigator.getGamepads?navigator.getGamepads():[])){if(!gp)continue;"
    "gp.buttons.forEach((v,i)=>{if((v.pressed||v.value>0.5)&&pad[i])b|=pad[i];});"
    "const ax=gp.axes[0]||0,ay=gp.axes[1]||0,cx=gp.axes[2]||0,cy=gp.axes[3]||0;"
    "if(Math.abs(ax)>0.15)x=Math.round(ax*80);if(Math.abs(ay)>0.15)y=Math.round(-ay*80);"
    "if(cx>0.5)b|=0x0001;if(cx<-0.5)b|=0x0002;if(cy>0.5)b|=0x0004;if(cy<-0.5)b|=0x0008;}"
    "const q='b='+b+'&x='+x+'&y='+y;if(q!=sent){sent=q;fetch('/input?'+q,{method:'POST'}).catch(()=>{});}}\n"
    "setInterval(send,16);addEventListener('gamepadconnected',e=>{s.dataset.pad=e.gamepad.id;});\n"
    "addEventListener('keydown',e=>{if(e.code in keys){e.preventDefault();if(!down.has(e.code)){down.add(e.code);send();}}});\n"
    "addEventListener('keyup',e=>{if(e.code in keys){e.preventDefault();down.delete(e.code);send();}});\n"
    "addEventListener('blur',()=>{down.clear();send();});\n"
    "async function loop(){try{const r=await fetch('/frame?after='+last);const b=new Uint8Array(await r.arrayBuffer());"
    "if(b.length>12){const d=new DataView(b.buffer),w=d.getUint32(0,true),h=d.getUint32(4,true);last=d.getUint32(8,true);"
    "if(c.width!=w||c.height!=h){c.width=w;c.height=h;}const im=g.createImageData(w,h),p=im.data;"
    "for(let i=0,j=12;i<w*h;i++,j+=3){p[i*4]=b[j];p[i*4+1]=b[j+1];p[i*4+2]=b[j+2];p[i*4+3]=255;}g.putImageData(im,0,0);shown++;"
    "const now=performance.now();if(now-t0>1000){s.textContent=Math.round(shown*1000/(now-t0))+' frames a second';shown=0;t0=now;}}}"
    "catch(e){await new Promise(r=>setTimeout(r,500));}requestAnimationFrame(loop);}loop();\n"
    "document.getElementById('fs').onclick=()=>c.requestFullscreen&&c.requestFullscreen();\n"
    "let ac=null,next=0,heard=-1;document.getElementById('snd').onclick=e=>{if(!ac){ac=new AudioContext();e.target.textContent='Sound playing';sound();}};\n"
    "async function sound(){try{const r=await fetch('/audio?after='+heard);const b=await r.arrayBuffer();if(b.byteLength>16){"
    "const d=new DataView(b),hz=d.getUint32(0,true),first=Number(d.getBigUint64(4,true)),n=(b.byteLength-16)>>2;"
    "if(heard>=0&&first>heard){next=0;}heard=first+n;const buf=ac.createBuffer(2,n,hz),L=buf.getChannelData(0),R=buf.getChannelData(1);"
    "for(let i=0;i<n;i++){L[i]=d.getInt16(16+i*4,true)/32768;R[i]=d.getInt16(18+i*4,true)/32768;}"
    "const src=ac.createBufferSource();src.buffer=buf;src.connect(ac.destination);"
    "if(next<ac.currentTime+0.02||next>ac.currentTime+0.5)next=ac.currentTime+0.08;src.start(next);next+=n/hz;}}"
    "catch(e){}setTimeout(sound,40);}\n"
    "const rec=document.getElementById('rec'),ddr=document.getElementById('ddr'),dg=ddr.getContext('2d'),ddrBtn=document.getElementById('ddrBtn');\n"
    "let ddrOn=true;ddrBtn.onclick=()=>{ddrOn=!ddrOn;ddr.style.display=ddrOn?'block':'none';ddrBtn.textContent=ddrOn?'Hide inputs':'Show inputs';};\n"
    "const BTNS=[[0x0200,'\\u25c4',0,'#38bdf8'],[0x0800,'\\u25b2',0,'#38bdf8'],[0x0400,'\\u25bc',0,'#38bdf8'],[0x0100,'\\u25ba',0,'#38bdf8'],"
    "[0x8000,'A',1,'#3b82f6'],[0x4000,'B',1,'#22c55e'],"
    "[0x0002,'C\\u25c4',2,'#facc15'],[0x0008,'C\\u25b2',2,'#facc15'],[0x0004,'C\\u25bc',2,'#facc15'],[0x0001,'C\\u25ba',2,'#facc15'],"
    "[0x1000,'START',3,'#ef4444'],[0x2000,'Z',3,'#a855f7'],[0x0020,'L',3,'#cbd5e1'],[0x0010,'R',3,'#cbd5e1']];\n"
    "const NM={A:0x8000,B:0x4000,Z:0x2000,START:0x1000,UP:0x0800,DOWN:0x0400,LEFT:0x0200,RIGHT:0x0100,L:0x0020,R:0x0010,CU:0x0008,CD:0x0004,CL:0x0002,CR:0x0001};\n"
    "let scriptNotes=[],curState={state:0,vi:0,b:0,x:0,y:0,ff:0},hist=[],lastVi=-1;\n"
    "fetch('/script').then(r=>r.text()).then(txt=>{\n"
    "  if(!txt.trim())return;\n"
    "  const evs=[];for(const part of txt.split(',')){const i=part.indexOf(':');if(i<1)continue;const vi=parseInt(part.slice(0,i),10);if(isNaN(vi))continue;\n"
    "    let b=0,sx=0,sy=0;for(const t of part.slice(i+1).split('+')){if(t.startsWith('SX='))sx=parseInt(t.slice(3),10)||0;else if(t.startsWith('SY='))sy=parseInt(t.slice(3),10)||0;else if(NM[t])b|=NM[t];}\n"
    "    if(sx<-25)b|=0x0200;if(sx>25)b|=0x0100;if(sy>25)b|=0x0800;if(sy<-25)b|=0x0400;evs.push({vi,b});}\n"
    "  for(let i=0;i<evs.length;i++){const e=evs[i],end=i+1<evs.length?evs[i+1].vi:e.vi+15;if(e.b)scriptNotes.push({start:e.vi,end,b:e.b});}\n"
    "}).catch(()=>{});\n"
    "function activeMask(st){let b=st.b|0;if(st.x<-25)b|=0x0200;if(st.x>25)b|=0x0100;if(st.y>25)b|=0x0800;if(st.y<-25)b|=0x0400;return b;}\n"
    "async function recPoll(){try{const d=await (await fetch('/record-status')).json();curState=d;\n"
    "  const m=activeMask(d);if(d.vi!==lastVi){lastVi=d.vi;hist.push({vi:d.vi,b:m});if(hist.length>360)hist.shift();}\n"
    "  if(!d.state){rec.style.display='none';}else{rec.style.display='block';\n"
    "    rec.textContent=d.ff?('\\u23e9 Fast-forwarding to VI '+d.ff+' (now VI '+d.vi+') \\u2014 press any button to take over early'):\n"
    "      d.state===1?('\\u25cf Recording playthrough \\u00b7 VI '+d.vi+' (replaying existing script \\u2014 press any button to take over)'):\n"
    "      ('\\u25cf Recording playthrough \\u00b7 VI '+d.vi+' (recording your inputs \\u2014 close window or Stop & save when done)');}}\n"
    "catch(e){}setTimeout(recPoll,33);}recPoll();\n"
    "function drawPill(x,y,w,h,col,lbl,glow){\n"
    "  dg.save();if(glow){dg.shadowColor=col;dg.shadowBlur=10;}dg.fillStyle=col;dg.beginPath();dg.roundRect(x,y,Math.max(w,22),h,4);dg.fill();\n"
    "  dg.fillStyle='#090d14';dg.font='bold 10px system-ui';dg.textAlign='center';dg.textBaseline='middle';dg.fillText(lbl,x+Math.max(w,22)/2,y+h/2+0.5);dg.restore();}\n"
    "function drawDdr(){if(ddrOn){const W=ddr.width,H=ddr.height,nowVi=curState.vi,mask=activeMask(curState);\n"
    "  const hasUpcoming=curState.state!==2&&scriptNotes.some(n=>n.end>=nowVi-10);const hitX=hasUpcoming?320:W-110,pxPerVi=2.2;\n"
    "  dg.clearRect(0,0,W,H);dg.fillStyle='#0a0d14';dg.fillRect(0,0,W,H);\n"
    "  dg.fillStyle='#111827';dg.fillRect(0,0,W,18);\n"
    "  dg.fillStyle='#94a3b8';dg.font='600 11px ui-monospace,monospace';dg.textAlign='left';dg.textBaseline='middle';\n"
    "  const tag=curState.ff?'\\u23e9 FF':curState.state===2?'\\u25cf REC':curState.state===1?'\\u25b6 REPLAY':'LIVE';\n"
    "  dg.fillStyle=curState.state===2?'#f87171':curState.ff?'#fbbf24':'#60a5fa';dg.fillText(tag+'  VI '+nowVi,8,9);\n"
    "  const held=BTNS.filter(x=>mask&x[0]).map(x=>x[1]).join(' + ')||'\\u2014';\n"
    "  dg.fillStyle='#e2e8f0';dg.textAlign='right';dg.fillText(held,W-8,9);\n"
    "  const laneY=[22,38,54,70],laneLbl=['DIR','A/B','C','SYS'];\n"
    "  for(let l=0;l<4;l++){dg.fillStyle=l%2?'#0d121d':'#0f1624';dg.fillRect(0,laneY[l]-2,W,15);\n"
    "    dg.fillStyle='#475569';dg.font='700 9px system-ui';dg.textAlign='left';dg.fillText(laneLbl[l],6,laneY[l]+6);}\n"
    "  for(const n of scriptNotes){if(n.end<nowVi-160||n.start>nowVi+220)continue;\n"
    "    const x1=hitX+(n.start-nowVi)*pxPerVi,x2=hitX+(n.end-nowVi)*pxPerVi;\n"
    "    for(const [bit,lbl,lane,col] of BTNS){if(!(n.b&bit))continue;const active=nowVi>=n.start&&nowVi<=n.end;\n"
    "      drawPill(x1,laneY[lane]-1,Math.max(24,x2-x1),13,col,lbl,active);}}\n"
    "  if(!hasUpcoming&&hist.length){for(const [bit,lbl,lane,col] of BTNS){let segStart=null;\n"
    "    for(let i=0;i<=hist.length;i++){const h=hist[i],on=h&&(h.b&bit);\n"
    "      if(on&&segStart===null)segStart=h.vi;\n"
    "      if((!on||i===hist.length)&&segStart!==null){const endVi=h?h.vi:nowVi;\n"
    "        const x1=hitX-(nowVi-segStart)*pxPerVi,x2=hitX-(nowVi-endVi)*pxPerVi;\n"
    "        if(x2>34)drawPill(Math.max(34,x1),laneY[lane]-1,Math.max(24,x2-Math.max(34,x1)),13,col,lbl,endVi>=nowVi-2);\n"
    "        segStart=null;}}}}\n"
    "  dg.strokeStyle='#f8fafc';dg.lineWidth=2;dg.beginPath();dg.moveTo(hitX,18);dg.lineTo(hitX,H);dg.stroke();\n"
    "  let rx=hitX+8;for(const [bit,lbl,lane,col] of BTNS){if(mask&bit){drawPill(hitX-12,laneY[lane]-1,24,13,col,lbl,true);}}\n"
    "  void rx;}requestAnimationFrame(drawDdr);}drawDdr();\n"
    "</script></body></html>";

static void reply(sock_t fd, const char *type, const void *body, size_t n) {
    char head[256];
    int k = snprintf(head, sizeof head, "HTTP/1.1 200 OK\r\nContent-Type: %s\r\nContent-Length: %zu\r\n"
                     "Cache-Control: no-store\r\nConnection: close\r\n\r\n", type, n);
    if (sock_write(fd, head, (size_t)k) < 0) return;
    for (size_t off = 0; off < n;) {
        long w = (long)sock_write(fd, (const char *)body + off, n - off);
        if (w <= 0) return;
        off += (size_t)w;
    }
}

static void *serve(void *arg) {
    sock_t server = (sock_t)(intptr_t)arg;
    for (;;) {
        sock_t fd = accept(server, NULL, NULL);
        if (sock_bad(fd)) continue;
        char req[2048];
        long n = (long)sock_read(fd, req, sizeof req - 1);
        if (n <= 0) { sock_close(fd); continue; }
        req[n] = 0;
        if (!strncmp(req, "GET / ", 6)) {
            reply(fd, "text/html; charset=utf-8", page, sizeof page - 1);
        } else if (!strncmp(req, "GET /frame", 10)) {
            const char *a = strstr(req, "after=");
            long after = a ? atol(a + 6) : -1;
            uint8_t *copy = NULL;
            size_t size = 0;
            for (int tries = 0; tries < 100; tries++) { /* wait up to a second for a frame newer than the page's */
                pthread_mutex_lock(&live_lock);
                if (frame && (long)frame_number != after) {
                    size = frame_size + 4;
                    copy = malloc(size);
                    memcpy(copy, frame, 8);
                    uint32_t num = (uint32_t)frame_number;
                    memcpy(copy + 8, &num, 4);
                    memcpy(copy + 12, frame + 8, frame_size - 8);
                }
                pthread_mutex_unlock(&live_lock);
                if (copy || lockstep) break; /* lockstep: the viewer asks once a retrace and takes what there is */
                sleep_ms(10);
            }
            reply(fd, "application/octet-stream", copy ? (const void *)copy : "", size);
            free(copy);
        } else if (!strncmp(req, "GET /audio", 10)) { /* hz, the first frame's number, then the frames after `after` */
            const char *a = strstr(req, "after=");
            long long after = a ? atoll(a + 6) : -1;
            pthread_mutex_lock(&live_lock);
            unsigned long long end = ring_end, start = end > RING / 2 ? end - RING / 2 : 0;
            if (after < 0) start = end > (unsigned long long)ring_hz / 10 ? end - ring_hz / 10 : 0; /* begin near now */
            else if ((unsigned long long)after > start) start = (unsigned long long)after;
            if (start > end) start = end;
            size_t n = (size_t)(end - start), size = 16 + n * 4;
            uint8_t *out = malloc(size);
            memcpy(out, &ring_hz, 4);
            memcpy(out + 4, &start, 8);
            memset(out + 12, 0, 4);
            for (size_t i = 0; i < n; i++) memcpy(out + 16 + i * 4, &ring[((start + i) % RING) * 2], 4);
            pthread_mutex_unlock(&live_lock);
            reply(fd, "application/octet-stream", out, size);
            free(out);
        } else if (lockstep && !strncmp(req, "POST /gate", 10)) {
            const char *t = strstr(req, "to=");
            pthread_mutex_lock(&live_lock);
            if (t) gate_to = strtoul(t + 3, NULL, 10);
            pthread_mutex_unlock(&live_lock);
            reply(fd, "text/plain", "", 0);
        } else if (lockstep && !strncmp(req, "GET /state", 10)) { /* the retrace the host is parked before, 0 while it runs */
            char text[96];
            pthread_mutex_lock(&live_lock);
            int k = snprintf(text, sizeof text, "{\"parked\":%lu,\"gate\":%lu}", parked_at, gate_to);
            pthread_mutex_unlock(&live_lock);
            reply(fd, "application/json", text, (size_t)k);
        } else if (lockstep && !strncmp(req, "GET /ram", 8)) { /* the 8 MB as parked before retrace vi, or nothing */
            const char *v = strstr(req, "vi=");
            unsigned long want = v ? strtoul(v + 3, NULL, 10) : 0;
            uint8_t *copy = NULL;
            pthread_mutex_lock(&live_lock);
            if (want && parked_at == want && gate_ram && (copy = malloc(0x800000))) memcpy(copy, gate_ram, 0x800000);
            pthread_mutex_unlock(&live_lock);
            reply(fd, "application/octet-stream", copy ? (const void *)copy : "", copy ? 0x800000 : 0);
            free(copy);
        } else if (!strncmp(req, "GET /record-status", 18)) {
            char text[160];
            uint16_t b = 0; int8_t sx = 0, sy = 0;
            port_pad_now(&b, &sx, &sy);
            int st = port_input_recording_state();
            int k = snprintf(text, sizeof text, "{\"state\":%d,\"vi\":%lu,\"b\":%u,\"x\":%d,\"y\":%d,\"ff\":%lu}",
                             st, port_vi_now(), (unsigned)b, (int)sx, (int)sy, port_fast_forward_target());
            reply(fd, "application/json", text, (size_t)k);
        } else if (!strncmp(req, "GET /script", 11)) {
            const char *s = port_input_script_text();
            reply(fd, "text/plain; charset=utf-8", s, strlen(s));
        } else if (!strncmp(req, "POST /input", 11)) {
            const char *b = strstr(req, "b="), *x = strstr(req, "x="), *y = strstr(req, "y=");
            pthread_mutex_lock(&live_lock);
            if (b) live_buttons = (uint16_t)atoi(b + 2);
            if (x) live_x = (int8_t)atoi(x + 2);
            if (y) live_y = (int8_t)atoi(y + 2);
            pthread_mutex_unlock(&live_lock);
            reply(fd, "text/plain", "", 0);
        } else {
            const char *nf = "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
            if (sock_write(fd, nf, strlen(nf)) < 0) { /* the page went */ }
        }
        sock_close(fd);
    }
    return NULL;
}

/* An app's own program, opened with no ROM named (an exported app, opened from the Finder): its settings are
   KEY=VALUE lines in ../Resources/port.env beside it (PORT_WINDOW, PORT_TITLE, PORT_APP), none overriding the
   environment. PORT_APP names the app's own folder for what it keeps (on a Mac ~/Library/Application Support/<it>):
   the saves (PORT_SAVE), the ROM chosen (PORT_ROM_MEMORY) and the log (stderr), which is also where it runs. */
void port_live_app(const char *argv0) {
#ifdef _WIN32 /* no exported app with its own window on Windows yet (ROADMAP.md) */
    (void)argv0;
}
#else
    char exe[4096], path[4200], line[1024];
    if (!argv0 || !realpath(argv0, exe)) return;
    char *slash = strrchr(exe, '/');
    if (!slash) return;
    *slash = 0;
    snprintf(path, sizeof path, "%s/../Resources/port.env", exe);
    FILE *f = fopen(path, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        char *eq = strchr(line, '=');
        if (eq && eq != line) { *eq = 0; setenv(line, eq + 1, 0); }
    }
    fclose(f);
    const char *app = getenv("PORT_APP"), *home = getenv("HOME");
    snprintf(path, sizeof path, "%s/../Resources/options.ini", exe); /* the project's port options (options.py) */
    setenv("PORT_OPTIONS", path, 0);
    snprintf(path, sizeof path, "%s/../Resources/splash.bin", exe); /* the port splash screen (window/splash.h), if the app has one */
    setenv("PORT_SPLASH", path, 0);
    if (!app || !*app || strchr(app, '/') || !home) return;
#ifdef __APPLE__
    snprintf(path, sizeof path, "%s/Library/Application Support/%s", home, app);
#else
    snprintf(path, sizeof path, "%s/.local/share/%s", home, app);
#endif
    mkdir(path, 0755);
    if (chdir(path) != 0) return;
    setenv("PORT_SAVE", "game.eep", 0);
    setenv("PORT_ROM_MEMORY", "rom-path", 0);
    if (!freopen("play.log", "w", stderr)) return;
    fprintf(stderr, "settings from %s/../Resources/port.env; keeping its files in %s\n", exe, path);
}
#endif

void port_live_start(void) {
    static int started;
    if (started) return;
    started = 1;
    const char *p = getenv("PORT_LIVE");
    if (getenv("PORT_WINDOW")) {
        if (port_sdl_start()) {
            window = 1;
            if (!getenv("PORT_RT64")) return;
        } else if (!p || getenv("PORT_RT64")) { fprintf(stderr, "PORT_WINDOW: the game can't open its window\n"); exit(5); } /* never run unseen */
        if (!window) fprintf(stderr, "PORT_WINDOW: playing in the browser instead\n");
    }
    if (!p) return;
#ifdef _WIN32
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa)) { fprintf(stderr, "PORT_LIVE: Winsock didn't start\n"); return; }
#endif
    sock_t server = socket(AF_INET, SOCK_STREAM, 0);
    int one = 1;
    setsockopt(server, SOL_SOCKET, SO_REUSEADDR, (const char *)&one, sizeof one);
    struct sockaddr_in a = {0};
    a.sin_family = AF_INET;
    a.sin_port = htons((uint16_t)atoi(p));
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK); /* this machine only */
    if (sock_bad(server) || bind(server, (struct sockaddr *)&a, sizeof a) || listen(server, 16)) {
        fprintf(stderr, "PORT_LIVE: can't listen on 127.0.0.1:%s\n", p);
        return;
    }
    active = 1;
    lockstep = getenv("PORT_LOCKSTEP") != NULL;
    pthread_t t;
    pthread_create(&t, NULL, serve, (void *)(intptr_t)server);
    pthread_detach(t);
    fprintf(stderr, "playing at http://127.0.0.1:%s/\n", p);
}

int port_live_active(void) { return active || window; }

/* The ROM to play when none was named: with PORT_WINDOW, the one the player chooses in the window (window/sdl.c). */
const char *port_live_rom(void) {
    if (!getenv("PORT_WINDOW")) return NULL;
    port_live_start();
    return window ? port_sdl_rom() : NULL;
}

/* The host's main thread, every retrace: the window's events and drawing (window/sdl.c); nothing for the browser. */
void port_live_pump(void) {
    if (window) port_sdl_pump();
}

/* The host's main thread, between retraces, while it waits for the next one: the window shows the picture again when
   the screen is due one ("60 fps", window/sdl.c). Nothing for the browser view. */
void port_live_tick(void) {
    if (window) port_sdl_tick();
}

void port_live_frame(const uint8_t *rgb, int w, int h) {
    if (window) { port_sdl_frame(rgb, w, h); return; }
    size_t n = 8 + (size_t)w * h * 3;
    pthread_mutex_lock(&live_lock);
    if (frame_size != n) { free(frame); frame = malloc(n); frame_size = n; }
    uint32_t dims[2] = {(uint32_t)w, (uint32_t)h};
    memcpy(frame, dims, 8);
    memcpy(frame + 8, rgb, n - 8);
    frame_number++;
    pthread_mutex_unlock(&live_lock);
}

int port_live_input(uint16_t *buttons, int8_t *x, int8_t *y) {
    if (window) return port_sdl_input(buttons, x, y);
    if (!active) return 0;
    pthread_mutex_lock(&live_lock);
    *buttons = live_buttons; *x = live_x; *y = live_y;
    pthread_mutex_unlock(&live_lock);
    return 1;
}

/* The other controllers (host.c's osContInit asks): 1 if a gamepad is plugged into port `i` (1 to 3), with what it holds.
   The browser view has only the first controller. */
int port_live_pad(int i, uint16_t *buttons, int8_t *x, int8_t *y) {
    return window ? port_sdl_pad(i, buttons, x, y) : 0;
}
/* Rumble Pak: does port `ch` have one (a gamepad that can shake, the choice on), and the game's motor on or off. */
int port_live_rumble_ok(int ch) { return window ? port_sdl_rumble_ok(ch) : 0; }
void port_live_rumble(int ch, int on) { if (window) port_sdl_rumble(ch, on); }

void port_live_audio(const int16_t *lr, int frames, int hz) {
    if (window) { port_sdl_audio(lr, frames, hz); return; }
    if (!active) return;
    pthread_mutex_lock(&live_lock);
    ring_hz = (uint32_t)hz;
    for (int i = 0; i < frames; i++, ring_end++) {
        ring[(ring_end % RING) * 2] = lr[i * 2];
        ring[(ring_end % RING) * 2 + 1] = lr[i * 2 + 1];
    }
    pthread_mutex_unlock(&live_lock);
}

/* The host's main thread, before each retrace (`next` is its number, `ram` its 8 MB of RDRAM): with PORT_LOCKSTEP, park until the viewer allows
   it. The game's threads are idle here (PORT_VTIME), so the RAM served meanwhile is whole. */
void port_live_gate(unsigned long next, const uint8_t *ram) {
    if (!lockstep) return;
    pthread_mutex_lock(&live_lock);
    parked_at = next;
    gate_ram = ram;
    pthread_mutex_unlock(&live_lock);
    for (;;) {
        pthread_mutex_lock(&live_lock);
        int go = next <= gate_to;
        if (go) parked_at = 0;
        pthread_mutex_unlock(&live_lock);
        if (go) return;
        sleep_ms(1);
    }
}
