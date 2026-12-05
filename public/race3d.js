/* 연말 음성 경마 - 3D 경마장
 * three.js(저장소에 포함된 vendor/three.module.min.js)만 사용. 외부 URL·모델 파일 없음.
 *
 * 말은 상자/원기둥/캡슐을 합쳐 절차적으로 만든다(mergeGeos). 다리는 어깨·무릎 두 관절을
 * 갤럽 주기에 맞춰 회전시켜 실제로 굽이치는 모습을 만든다.
 *
 * 호스트 화면(host.html)의 클래식 스크립트가 window.RACE_STATE 에 서버 상태를 넣어 주면
 * 이 모듈이 매 프레임 위치를 보간해 그리고, 점수판의 % / 진행바도 같이 부드럽게 맞춘다.
 */
import * as THREE from './vendor/three.module.min.js';

const LANE_W = 3.1;
const LEN = 100;

/* ------------------------------------------------------------------ 유틸 */
function mergeGeos(list) {
  const pos = [], nor = [], uv = [];
  for (const g0 of list) {
    const g = g0.index ? g0.toNonIndexed() : g0;
    const p = g.attributes.position.array;
    const n = g.attributes.normal.array;
    const u = g.attributes.uv && g.attributes.uv.array;
    for (let i = 0; i < p.length; i++) pos.push(p[i]);
    for (let i = 0; i < n.length; i++) nor.push(n[i]);
    if (u) { for (let i = 0; i < u.length; i++) uv.push(u[i]); }
    else { for (let i = 0; i < (p.length / 3) * 2; i++) uv.push(0); }
    if (g !== g0) g.dispose();
    g0.dispose();
  }
  const out = new THREE.BufferGeometry();
  out.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  out.setAttribute('normal', new THREE.Float32BufferAttribute(nor, 3));
  out.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  return out;
}

/* 두 점 사이를 잇는 원기둥(위·아래 반지름 지정) */
function limbGeo(rTop, rBot, from, to, seg = 10) {
  const a = new THREE.Vector3(from[0], from[1], from[2]);
  const b = new THREE.Vector3(to[0], to[1], to[2]);
  const dir = new THREE.Vector3().subVectors(b, a);
  const len = Math.max(0.001, dir.length());
  const geo = new THREE.CylinderGeometry(rTop, rBot, len, seg, 1);
  geo.translate(0, len / 2, 0);
  const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
  geo.applyQuaternion(q);
  geo.translate(a.x, a.y, a.z);
  return geo;
}

function place(geo, p, rot, scl) {
  if (rot) {
    if (rot[0]) geo.rotateX(rot[0]);
    if (rot[1]) geo.rotateY(rot[1]);
    if (rot[2]) geo.rotateZ(rot[2]);
  }
  if (scl && (scl[0] !== 1 || scl[1] !== 1 || scl[2] !== 1)) geo.scale(scl[0], scl[1], scl[2]);
  if (p) geo.translate(p[0], p[1], p[2]);
  return geo;
}

function canvasTex(w, h, draw) {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

/* ------------------------------------------------------- 트랙 바닥 텍스처 */
function makeTrackTexture(n, colors) {
  const W = 2048;
  const LH = 150;
  const H = LH * n;
  return canvasTex(W, H, (g) => {
    // 길이 방향 그라데이션 (출발은 차갑게, 결승 쪽은 따뜻하게)
    const base = g.createLinearGradient(0, 0, W, 0);
    base.addColorStop(0, '#15151f');
    base.addColorStop(0.45, '#1d1d2a');
    base.addColorStop(0.82, '#262034');
    base.addColorStop(1, '#33243a');
    g.fillStyle = base;
    g.fillRect(0, 0, W, H);

    for (let i = 0; i < n; i++) {
      // 캔버스 위쪽 = 트랙 먼 쪽 = 마지막 레인
      const y = (n - 1 - i) * LH;
      const c = new THREE.Color(colors[i] || '#888888');
      const rgb = [Math.round(c.r * 255), Math.round(c.g * 255), Math.round(c.b * 255)];
      const lg = g.createLinearGradient(0, 0, W, 0);
      lg.addColorStop(0, 'rgba(' + rgb + ',0.16)');
      lg.addColorStop(0.5, 'rgba(' + rgb + ',0.20)');
      lg.addColorStop(1, 'rgba(' + rgb + ',0.36)');
      g.fillStyle = lg;
      g.fillRect(0, y, W, LH);
      // 레인 안쪽 결
      g.fillStyle = 'rgba(255,255,255,0.022)';
      g.fillRect(0, y, W, LH / 2);
      // 레인 경계선 (점선)
      g.strokeStyle = 'rgba(255,255,255,0.22)';
      g.lineWidth = 4;
      g.setLineDash([36, 26]);
      g.beginPath();
      g.moveTo(0, y);
      g.lineTo(W, y);
      g.stroke();
      g.setLineDash([]);
    }
    // 바깥 테두리
    g.strokeStyle = 'rgba(255,255,255,0.22)';
    g.lineWidth = 6;
    g.strokeRect(0, 0, W, H);

    // 10m 눈금 (짧은 선만: 비스듬히 봐도 번지지 않게)
    for (let m = 10; m < LEN; m += 10) {
      const x = (m / LEN) * W;
      g.strokeStyle = m % 50 === 0 ? 'rgba(255,255,255,0.20)' : 'rgba(255,255,255,0.09)';
      g.lineWidth = 3;
      g.beginPath();
      g.moveTo(x, 0);
      g.lineTo(x, H);
      g.stroke();
    }

    // 출발선 (말 코끝이 이 선에 닿도록 1.5m 앞에 그린다)
    const sx = (1.5 / LEN) * W;
    g.fillStyle = 'rgba(255,255,255,0.5)';
    g.fillRect(sx, 0, 12, H);

    // 결승선 (체커)
    const fx = W - 74;
    const cell = 24;
    for (let yy = 0; yy < H; yy += cell) {
      for (let xx = 0; xx < 3; xx++) {
        g.fillStyle = ((Math.floor(yy / cell) + xx) % 2 === 0) ? 'rgba(255,255,255,0.95)' : 'rgba(20,16,28,0.95)';
        g.fillRect(fx + xx * cell, yy, cell, cell);
      }
    }
    g.fillStyle = 'rgba(255,209,102,0.85)';
    g.fillRect(W - 6, 0, 6, H);
  });
}

function makeSkyTexture() {
  return canvasTex(64, 512, (g, w, h) => {
    const gr = g.createLinearGradient(0, 0, 0, h);
    gr.addColorStop(0, '#05040b');
    gr.addColorStop(0.45, '#150e28');
    gr.addColorStop(0.72, '#3a1c3c');
    gr.addColorStop(0.88, '#5b2440');
    gr.addColorStop(1, '#1a0e1e');
    g.fillStyle = gr;
    g.fillRect(0, 0, w, h);
  });
}

function makeShadowTexture() {
  return canvasTex(128, 128, (g) => {
    const gr = g.createRadialGradient(64, 64, 4, 64, 64, 62);
    gr.addColorStop(0, 'rgba(0,0,0,0.55)');
    gr.addColorStop(0.55, 'rgba(0,0,0,0.28)');
    gr.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = gr;
    g.fillRect(0, 0, 128, 128);
  });
}

function makeBannerTexture(title) {
  const txt = String(title || '').trim().slice(0, 40);
  return canvasTex(1024, 112, (g, w, h) => {
    g.fillStyle = '#120d1c';
    g.fillRect(0, 0, w, h);
    // 체커 테두리
    const cell = 22;
    for (let x = 0; x < w; x += cell) {
      g.fillStyle = ((x / cell) % 2 === 0) ? '#f5f5fa' : '#141020';
      g.fillRect(x, 0, cell, cell);
      g.fillRect(x, h - cell, cell, cell);
    }
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    g.fillStyle = '#ffd166';
    if (txt) {
      let size = 56;
      g.font = '900 ' + size + 'px system-ui, "Malgun Gothic", sans-serif';
      while (g.measureText(txt).width > w - 140 && size > 22) {
        size -= 4;
        g.font = '900 ' + size + 'px system-ui, "Malgun Gothic", sans-serif';
      }
      g.fillText(txt, w / 2, h / 2 + 2);
    } else {
      g.font = '900 52px system-ui, sans-serif';
      g.fillText('F I N I S H', w / 2, h / 2 + 2);
    }
  });
}

/* 팀 사진/로고를 동그랗게 잘라 배지 텍스처로 만든다. 사진이 없으면 팀 이름 첫 글자. */
function badgeTexture(opts) {
  const img = opts.img || null;
  const color = opts.color || '#ffd166';
  const letter = String(opts.letter || '?').slice(0, 1);
  return canvasTex(256, 256, (g, w, h) => {
    const cx = w / 2, cy = h / 2;
    g.clearRect(0, 0, w, h);
    // 팀 색 테두리
    g.beginPath();
    g.arc(cx, cy, 126, 0, Math.PI * 2);
    g.fillStyle = color;
    g.fill();
    // 안쪽 (사진 영역)
    g.save();
    g.beginPath();
    g.arc(cx, cy, 112, 0, Math.PI * 2);
    g.clip();
    if (img) {
      const iw = img.naturalWidth || img.width;
      const ih = img.naturalHeight || img.height;
      const s = Math.min(iw, ih);
      g.drawImage(img, (iw - s) / 2, (ih - s) / 2, s, s, 0, 0, w, h);
    } else {
      g.fillStyle = color;
      g.fillRect(0, 0, w, h);
      g.fillStyle = 'rgba(255,255,255,0.94)';
      g.font = '900 128px system-ui, "Malgun Gothic", sans-serif';
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.fillText(letter, cx, cy + 8);
    }
    g.restore();
    // 흰 테두리 + 위쪽 광택
    g.beginPath();
    g.arc(cx, cy, 112, 0, Math.PI * 2);
    g.lineWidth = 9;
    g.strokeStyle = 'rgba(255,255,255,0.92)';
    g.stroke();
    const gloss = g.createLinearGradient(0, 0, 0, h);
    gloss.addColorStop(0, 'rgba(255,255,255,0.30)');
    gloss.addColorStop(0.42, 'rgba(255,255,255,0.04)');
    gloss.addColorStop(1, 'rgba(0,0,0,0.16)');
    g.beginPath();
    g.arc(cx, cy, 112, 0, Math.PI * 2);
    g.fillStyle = gloss;
    g.fill();
  });
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const im = new Image();
    im.onload = () => resolve(im);
    im.onerror = () => reject(new Error('image'));
    im.src = url;
  });
}

/* ------------------------------------------------------------------ 말 */
const COATS = [0x8a5a33, 0x3a3230, 0x9c6b3f, 0xcabda9, 0x5d4030, 0xd8b078];

function buildHorse(idx, teamColor, teamName) {
  const g = new THREE.Group();
  g.scale.setScalar(1.22);
  const coatMat = new THREE.MeshStandardMaterial({ color: COATS[idx % COATS.length], roughness: 0.6, metalness: 0.04 });
  const darkMat = new THREE.MeshStandardMaterial({ color: 0x151110, roughness: 0.78 });
  const teamMat = new THREE.MeshStandardMaterial({
    color: new THREE.Color(teamColor), roughness: 0.42, metalness: 0.08,
    emissive: new THREE.Color(teamColor).multiplyScalar(0.16)
  });

  /* --- 몸통 (한 덩어리로 합쳐 draw call 절약) --- */
  const bodyParts = [];
  bodyParts.push(place(new THREE.CapsuleGeometry(0.31, 0.86, 7, 16), [0, 1.20, 0], [0, 0, Math.PI / 2], [1, 1.04, 0.86]));
  bodyParts.push(place(new THREE.SphereGeometry(0.30, 16, 12), [0.53, 1.21, 0], null, [1.05, 1.05, 0.88]));
  bodyParts.push(place(new THREE.SphereGeometry(0.325, 16, 12), [-0.57, 1.21, 0], null, [1.06, 1.0, 0.9]));
  bodyParts.push(limbGeo(0.135, 0.225, [0.60, 1.34, 0], [0.96, 1.96, 0], 12));       // 목
  bodyParts.push(limbGeo(0.075, 0.135, [1.00, 1.99, 0], [1.33, 1.77, 0], 10));       // 머리
  bodyParts.push(place(new THREE.SphereGeometry(0.095, 10, 8), [1.36, 1.745, 0], null, [1.1, 0.95, 0.9]));  // 입
  bodyParts.push(place(new THREE.SphereGeometry(0.125, 10, 8), [1.06, 1.92, 0], null, [1, 1, 1]));          // 볼
  bodyParts.push(place(new THREE.ConeGeometry(0.042, 0.13, 8), [1.0, 2.07, 0.065], [0.16, 0, 0]));
  bodyParts.push(place(new THREE.ConeGeometry(0.042, 0.13, 8), [1.0, 2.07, -0.065], [-0.16, 0, 0]));
  const body = new THREE.Mesh(mergeGeos(bodyParts), coatMat);
  g.add(body);

  /* --- 갈기: 목 등선을 따라 --- */
  const maneParts = [];
  const nFrom = [0.60, 1.36], nTo = [0.99, 2.02];
  const nAng = Math.atan2(nTo[0] - nFrom[0], nTo[1] - nFrom[1]);   // 목 기울기
  for (let k = 0; k < 9; k++) {
    const t = k / 8;
    const x = nFrom[0] + (nTo[0] - nFrom[0]) * t;
    const y = nFrom[1] + (nTo[1] - nFrom[1]) * t;
    // 목 표면 바깥쪽으로 살짝
    maneParts.push(place(new THREE.BoxGeometry(0.075, 0.15 - t * 0.04, 0.045),
      [x - 0.06, y + 0.02, 0], [0, 0, nAng * 0.55], [1, 1, 1]));
  }
  maneParts.push(place(new THREE.BoxGeometry(0.075, 0.1, 0.045), [0.97, 2.05, 0], [0, 0, 0.3]));  // 앞머리
  const mane = new THREE.Mesh(mergeGeos(maneParts), darkMat);
  g.add(mane);

  /* --- 팀 색 안장천 + 머리띠 + 목걸이 --- */
  const teamParts = [];
  teamParts.push(place(new THREE.BoxGeometry(0.46, 0.04, 0.5), [-0.05, 1.51, 0]));                       // 등판
  teamParts.push(place(new THREE.BoxGeometry(0.42, 0.24, 0.02), [-0.05, 1.37, 0.262], [0.1, 0, 0]));     // 옆천
  teamParts.push(place(new THREE.BoxGeometry(0.42, 0.24, 0.02), [-0.05, 1.37, -0.262], [-0.1, 0, 0]));
  teamParts.push(place(new THREE.BoxGeometry(0.06, 0.05, 0.24), [0.985, 1.955, 0], [0, 0, -0.6]));        // 머리띠
  const teamMesh = new THREE.Mesh(mergeGeos(teamParts), teamMat);
  g.add(teamMesh);

  /* --- 다리 4개: 어깨(위) + 무릎(아래) 두 관절 --- */
  const legs = [];
  const spec = [
    { x: 0.50, z: 0.19, hind: false, ph: 0.0 },
    { x: 0.50, z: -0.19, hind: false, ph: Math.PI * 0.92 },
    { x: -0.55, z: 0.20, hind: true, ph: Math.PI * 0.45 },
    { x: -0.55, z: -0.20, hind: true, ph: Math.PI * 1.37 }
  ];
  for (const s of spec) {
    const L1 = s.hind ? 0.56 : 0.52;
    const L2 = 0.42;
    const pivotY = s.hind ? 1.06 : 1.02;
    const pg = new THREE.Group();
    pg.position.set(s.x, pivotY, s.z);
    const upperGeo = limbGeo(s.hind ? 0.072 : 0.058, s.hind ? 0.125 : 0.098, [0, 0, 0], [0, -L1, 0], 8);
    pg.add(new THREE.Mesh(upperGeo, coatMat));

    const kg = new THREE.Group();
    kg.position.set(0, -L1, 0);
    const lowerParts = [
      limbGeo(0.042, 0.055, [0, 0, 0], [0, -L2, 0], 8),
      place(new THREE.BoxGeometry(0.105, 0.085, 0.125), [0, -L2 - 0.025, 0.01])
    ];
    kg.add(new THREE.Mesh(mergeGeos(lowerParts), darkMat));

    const wrap = new THREE.Mesh(new THREE.CylinderGeometry(0.062, 0.055, 0.17, 10), teamMat);
    wrap.position.set(0, -0.1, 0);
    kg.add(wrap);

    pg.add(kg);
    g.add(pg);
    legs.push({ pivot: pg, knee: kg, ph: s.ph, hind: s.hind, rest: (s.hind ? -0.1 : 0.03) });
  }

  /* --- 꼬리 3마디 (마디마다 앞 마디 끝에 붙는다) --- */
  const tail = [];
  let parent = g;
  const segLen = [0.26, 0.24, 0.2];
  for (let k = 0; k < 3; k++) {
    const seg = new THREE.Group();
    if (k === 0) seg.position.set(-0.88, 1.42, 0);
    else seg.position.set(0, -segLen[k - 1], 0);
    const geo = limbGeo(0.05 - k * 0.013, 0.072 - k * 0.016, [0, 0, 0], [0, -segLen[k], 0], 7);
    seg.add(new THREE.Mesh(geo, darkMat));
    parent.add(seg);
    parent = seg;
    tail.push(seg);
  }
  tail[0].rotation.z = -1.05;
  tail[1].rotation.z = 0.28;
  tail[2].rotation.z = 0.2;

  /* --- 접지 그림자 --- */
  const shadow = new THREE.Mesh(
    new THREE.PlaneGeometry(2.7, 1.2),
    new THREE.MeshBasicMaterial({ map: SHADOW_TEX, transparent: true, depthWrite: false, opacity: 0.95 })
  );
  shadow.rotation.x = -Math.PI / 2;
  shadow.position.y = 0.012;
  g.add(shadow);

  /* --- 팀 사진/로고 배지 (항상 카메라를 바라보는 빌보드) --- */
  const letter = Array.from(String(teamName || '?'))[0] || '?';
  const badgeMat = new THREE.SpriteMaterial({
    map: badgeTexture({ letter, color: teamColor }),
    transparent: true, depthWrite: false
  });
  const badge = new THREE.Sprite(badgeMat);
  badge.scale.set(1.35, 1.35, 1);
  badge.position.set(-0.18, 3.02, 0);
  g.add(badge);

  return {
    group: g, legs, tail, shadow, x: 0, speed: 0, gait: Math.random() * 6.28, idx,
    badge, badgeMat, badgeKey: '', badgeKind: 'letter'
  };
}

/* ------------------------------------------------------------------ 본체 */
let SHADOW_TEX = null;

export function start(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  /* GPU가 없어 소프트웨어로 그리는 환경(원격 데스크톱·가상머신)에서는 해상도를 낮춰
     화면이 버벅이지 않게 한다. ?hq=1 이면 강제로 고화질. */
  let software = false;
  try {
    const gl = renderer.getContext();
    const dbg = gl.getExtension('WEBGL_debug_renderer_info');
    const name = dbg ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL)) : '';
    software = /swiftshader|software|llvmpipe|basic render/i.test(name);
  } catch (e) { }
  const hq = new URLSearchParams(location.search).get('hq') === '1';
  renderer.setPixelRatio(software && !hq ? 0.62 : Math.min(window.devicePixelRatio || 1, 1.75));

  SHADOW_TEX = makeShadowTexture();

  const scene = new THREE.Scene();
  scene.background = makeSkyTexture();
  scene.fog = new THREE.Fog(0x150d22, 55, 260);

  const camera = new THREE.PerspectiveCamera(40, 1.6, 0.5, 600);
  camera.position.set(6, 12, 26);

  /* --- 조명 (그림자맵 없이 가볍게) --- */
  scene.add(new THREE.HemisphereLight(0xcfdcff, 0x3a2430, 1.9));
  const key = new THREE.DirectionalLight(0xfff0d8, 3.0);
  key.position.set(-30, 55, 70);
  scene.add(key);
  const rim = new THREE.DirectionalLight(0xb59bff, 1.5);
  rim.position.set(60, 30, -50);
  scene.add(rim);
  const fill = new THREE.DirectionalLight(0x6f97ff, 0.9);
  fill.position.set(-30, 14, -40);
  scene.add(fill);

  /* --- 경기장 --- */
  const world = new THREE.Group();
  scene.add(world);

  const groundTex = canvasTex(512, 512, (g, w, h) => {
    const gr = g.createRadialGradient(w / 2, h / 2, 20, w / 2, h / 2, w * 0.7);
    gr.addColorStop(0, '#1e2c22');
    gr.addColorStop(0.5, '#151f1e');
    gr.addColorStop(1, '#0b0b13');
    g.fillStyle = gr;
    g.fillRect(0, 0, w, h);
    // 잔디 결 (멀리서도 바닥이 밋밋하지 않게)
    for (let i = 0; i < 64; i++) {
      g.fillStyle = i % 2 ? 'rgba(255,255,255,0.012)' : 'rgba(0,0,0,0.05)';
      g.fillRect(i * (w / 64), 0, w / 64, h);
    }
    for (let i = 0; i < 900; i++) {
      g.fillStyle = 'rgba(255,255,255,' + (0.02 + Math.random() * 0.05) + ')';
      g.fillRect(Math.random() * w, Math.random() * h, 1, 1);
    }
  });
  groundTex.wrapS = groundTex.wrapT = THREE.RepeatWrapping;
  groundTex.repeat.set(6, 4);
  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(420, 260),
    new THREE.MeshStandardMaterial({ map: groundTex, roughness: 1, metalness: 0 })
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.set(LEN / 2, -0.06, 0);
  world.add(ground);

  let trackMesh = null;
  let trackWidth = 0;

  function buildTrack(n, colors) {
    if (trackMesh) { world.remove(trackMesh); trackMesh.geometry.dispose(); trackMesh.material.map.dispose(); trackMesh.material.dispose(); }
    trackWidth = n * LANE_W;
    const tex = makeTrackTexture(n, colors);
    tex.anisotropy = renderer.capabilities.getMaxAnisotropy ? Math.min(8, renderer.capabilities.getMaxAnisotropy()) : 4;
    const geo = new THREE.PlaneGeometry(LEN, trackWidth);
    geo.rotateX(-Math.PI / 2);
    const mat = new THREE.MeshStandardMaterial({ map: tex, roughness: 0.92, metalness: 0.02 });
    trackMesh = new THREE.Mesh(geo, mat);
    trackMesh.position.set(LEN / 2, 0, 0);
    world.add(trackMesh);
    buildRails(n);
  }

  let rails = null;
  function buildRails(n) {
    if (rails) { world.remove(rails); rails = null; }
    rails = new THREE.Group();
    const w = n * LANE_W;
    const railMat = new THREE.MeshStandardMaterial({ color: 0xf2f4ff, roughness: 0.4, metalness: 0.25, emissive: 0x223355, emissiveIntensity: 0.35 });
    // 카메라 쪽(가까운 쪽)에는 난간을 두지 않아 말이 가려지지 않게 한다
    for (const side of [-1]) {
      const bar = new THREE.Mesh(new THREE.BoxGeometry(LEN + 6, 0.1, 0.1), railMat);
      bar.position.set(LEN / 2, 0.82, side * (w / 2 + 0.55));
      rails.add(bar);
      for (let m = 0; m <= LEN; m += 10) {
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.82, 0.08), railMat);
        post.position.set(m, 0.41, side * (w / 2 + 0.55));
        rails.add(post);
      }
    }
    world.add(rails);
  }

  /* --- 결승 아치 --- */
  const finish = new THREE.Group();
  const postMat = new THREE.MeshStandardMaterial({ color: 0x1b1726, roughness: 0.6, metalness: 0.2 });
  const goldMat = new THREE.MeshStandardMaterial({ color: 0xffd166, emissive: 0xffb020, emissiveIntensity: 0.5, roughness: 0.35 });
  const bannerMat = new THREE.MeshBasicMaterial({ map: makeBannerTexture(''), side: THREE.DoubleSide });
  let bannerTitle = '';
  function setBannerTitle(v) {
    const t = String(v || '').trim();
    if (t === bannerTitle) return;
    bannerTitle = t;
    const old = bannerMat.map;
    bannerMat.map = makeBannerTexture(t);
    bannerMat.needsUpdate = true;
    if (old) old.dispose();
  }

  function buildFinish(n) {
    finish.clear();
    const w = n * LANE_W + 3.4;
    for (const side of [-1, 1]) {
      const post = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.2, 5.2, 10), postMat);
      post.position.set(0, 2.6, side * (w / 2));
      finish.add(post);
      const cap = new THREE.Mesh(new THREE.SphereGeometry(0.26, 10, 8), goldMat);
      cap.position.set(0, 5.25, side * (w / 2));
      finish.add(cap);
    }
    const bar = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.14, w), goldMat);
    bar.position.set(0, 5.1, 0);
    finish.add(bar);
    const banner = new THREE.Mesh(new THREE.PlaneGeometry(w * 0.82, 1.5), bannerMat);
    banner.position.set(0, 4.25, 0);
    banner.rotation.y = Math.PI / 2;
    finish.add(banner);
    finish.position.x = LEN;
    world.add(finish);
  }

  /* --- 관중석 + 조명 (가볍게) --- */
  (function stadium() {
    const tierMat = [0x2a2340, 0x241e38, 0x2f2748, 0x261f3a];
    const dots = [];
    for (let k = 0; k < 4; k++) {
      const box = new THREE.Mesh(new THREE.BoxGeometry(180, 1.5 + k * 1.4, 4.0),
        new THREE.MeshStandardMaterial({ color: tierMat[k], roughness: 0.95 }));
      box.position.set(LEN / 2, 0.9 + k * 1.4, -10.5 - k * 4.2);
      world.add(box);
      // 관중 불빛 (계단마다)
      for (let i = 0; i < 260; i++) {
        dots.push((Math.random() - 0.5) * 170 + LEN / 2,
          1.6 + k * 1.4 + Math.random() * 1.0,
          -9.2 - k * 4.2 - Math.random() * 2.6);
      }
      // 계단 앞 밝은 띠
      const strip = new THREE.Mesh(new THREE.BoxGeometry(180, 0.08, 0.12),
        new THREE.MeshBasicMaterial({ color: 0x6b4fa8, transparent: true, opacity: 0.65 }));
      strip.position.set(LEN / 2, 0.9 + k * 1.4 - 0.75 + 1.4, -10.5 - k * 4.2 - 2.0);
      world.add(strip);
    }
    const pg = new THREE.BufferGeometry();
    pg.setAttribute('position', new THREE.Float32BufferAttribute(dots, 3));
    const pm = new THREE.PointsMaterial({ color: 0xffe3b0, size: 0.3, sizeAttenuation: true, transparent: true, opacity: 0.95 });
    world.add(new THREE.Points(pg, pm));

    // 조명 기둥
    const poleMat = new THREE.MeshBasicMaterial({ color: 0x8b6cff, transparent: true, opacity: 0.45 });
    for (let i = 0; i < 7; i++) {
      const p = new THREE.Mesh(new THREE.BoxGeometry(0.16, 14, 0.16), poleMat);
      p.position.set(-6 + i * 18, 7, -9.5);
      world.add(p);
    }

    // 관중석 뒤 옅은 빛무리
    const halo = new THREE.Mesh(new THREE.PlaneGeometry(260, 60),
      new THREE.MeshBasicMaterial({ color: 0x2b1440, transparent: true, opacity: 0.85 }));
    halo.position.set(LEN / 2, 24, -34);
    world.add(halo);
  })();

  /* --- 말들 --- */
  let horses = [];
  let nTeams = 0;
  let colors = [];

  function syncTeams(teams) {
    const n = teams.length;
    const cols = teams.map(t => t.color);
    const sig = n + ':' + cols.join(',');
    if (sig === lastSig) return;
    lastSig = sig;
    if (n !== nTeams) {
      for (const h of horses) removeHorse(h);
      horses = [];
      nTeams = n;
      buildTrack(n, cols);
      buildFinish(n);
      for (let i = 0; i < n; i++) {
        const h = buildHorse(i, cols[i], teams[i] && teams[i].name);
        h.group.position.set(0, 0, laneZ(i, n));
        h.group.visible = true;
        world.add(h.group);
        horses.push(h);
      }
    } else {
      buildTrack(n, cols);
    }
    colors = cols.slice();
  }
  let lastSig = '';

  function removeHorse(h) {
    world.remove(h.group);
    if (h.badgeMat) { if (h.badgeMat.map) h.badgeMat.map.dispose(); h.badgeMat.dispose(); }
  }

  /* 배지 텍스처 교체: 사진이 있으면 사진, 없으면 팀 이름 첫 글자 */
  function applyBadge(h, tex, kind) {
    const old = h.badgeMat.map;
    h.badgeMat.map = tex;
    h.badgeMat.needsUpdate = true;
    h.badgeKind = kind;
    if (old) old.dispose();
  }

  function updateBadge(i, t, room) {
    const h = horses[i];
    if (!h) return;
    const key = t.logoVer + '|' + t.name + '|' + (t.hasLogo ? 1 : 0) + '|' + (colors[i] || '');
    if (h.badgeKey === key) return;
    h.badgeKey = key;
    const color = colors[i] || '#ffd166';
    const letter = Array.from(String(t.name || '?'))[0] || '?';
    if (t.hasLogo) {
      const url = '/api/logo?room=' + encodeURIComponent(room) + '&team=' + i + '&v=' + t.logoVer;
      loadImage(url).then((im) => {
        if (h.badgeKey !== key) return;
        applyBadge(h, badgeTexture({ img: im, color, letter }), 'logo');
      }).catch(() => {
        if (h.badgeKey !== key) return;
        applyBadge(h, badgeTexture({ letter, color }), 'letter');
      });
    } else {
      applyBadge(h, badgeTexture({ letter, color }), 'letter');
    }
  }

  function laneZ(i, n) { return ((n - 1) / 2 - i) * LANE_W; }

  /* --- 결승 버스트 --- */
  const bursts = [];
  function finishBurst(i, color) {
    const geo = new THREE.RingGeometry(0.4, 0.62, 32);
    const mat = new THREE.MeshBasicMaterial({ color: new THREE.Color(color), transparent: true, opacity: 0.9, side: THREE.DoubleSide });
    const m = new THREE.Mesh(geo, mat);
    m.rotation.x = -Math.PI / 2;
    m.position.set(LEN, 0.05, laneZ(i, nTeams));
    world.add(m);
    bursts.push({ mesh: m, t: 0, mat });
  }

  /* --- 상태 읽기 --- */
  const cam = { x: 0, y: 12, z: 26, lookX: 0, dist: 24, tx: 0, tdist: 24 };
  let camPitch = 0.40, camMin = 12, zoomMul = 1;
  let fpsN = 0, fpsT = performance.now(), fps = 0;
  let updMs = 0, drawMs = 0;
  let labelT = 0;
  let prev = performance.now();
  let finishSeen = [];

  function resize() {
    const r = canvas.getBoundingClientRect();
    const w = Math.max(1, Math.floor(r.width));
    const h = Math.max(1, Math.floor(r.height));
    if (canvas.width === w && canvas.height === h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }

  function frame(now) {
    requestAnimationFrame(frame);
    const rawDt = Math.max(0.001, (now - prev) / 1000);
    prev = now;
    const dt = Math.min(0.4, rawDt);            // 위치·애니메이션 (실시간)
    const dtPhys = Math.min(0.05, rawDt);       // 카메라 등 부드러움용
    resize();

    fpsN++;
    if (now - fpsT > 500) { fps = fpsN * 1000 / (now - fpsT); fpsN = 0; fpsT = now; }

    const S = window.RACE_STATE;
    if (S && S.teams && S.teams.length) syncTeams(S.teams);
    if (S && S.teams) {
      setBannerTitle(S.title);
      for (let i = 0; i < horses.length; i++) {
        const t = S.teams[i];
        if (t) updateBadge(i, t, S.room || '');
      }
    }

    const phase = S ? S.phase : 'lobby';

    /* 위치 보간 + 갤럽 */
    let minX = Infinity, maxX = -Infinity;
    for (let i = 0; i < horses.length; i++) {
      const h = horses[i];
      const target = (S && S.teams[i]) ? S.teams[i].progress : 0;
      const before = h.x;
      h.x += (target - h.x) * (1 - Math.exp(-dt * 8));
      const v = (h.x - before) / dt;
      h.speed = h.speed * 0.82 + v * 0.18;
      // 갤럽 주기: 속도에 따라 빨라진다
      const hz = 1.35 + Math.min(h.speed, 9) * 0.30;
      h.gait += dt * hz * Math.PI * 2;
      const amt = Math.min(1, Math.max(0, h.speed / 1.6));
      const t = h.gait;

      for (const L of h.legs) {
        const s = Math.sin(t + L.ph);
        L.pivot.rotation.z = L.rest + (L.hind ? -0.5 : 0.62) * s * amt;
        // 무릎: 앞다리는 들 때 접히고, 뒷다리는 반대로
        const bend = Math.max(0, Math.sin(t + L.ph + (L.hind ? -1.9 : 1.9)));
        L.knee.rotation.z = (L.hind ? 1 : -1) * bend * (L.hind ? 0.55 : 0.95) * amt;
      }

      const bob = Math.sin(t * 2) * 0.055 * amt;
      h.group.position.set(h.x, bob, laneZ(i, nTeams) + Math.sin(t * 0.35 + i) * 0.06);
      h.group.rotation.z = Math.sin(t * 2 + 0.7) * 0.045 * amt;

      for (let k = 0; k < h.tail.length; k++) {
        const seg = h.tail[k];
        seg.rotation.y = Math.sin(t * 0.9 + k * 0.8 + i) * 0.16 * (0.4 + amt);
        if (k === 0) seg.rotation.z = -0.95 + Math.sin(t * 1.7) * 0.12 * amt;
      }

      if (minX > h.x) minX = h.x;
      if (maxX < h.x) maxX = h.x;

      // 결승 통과 버스트
      const f = S && S.teams[i] ? S.teams[i].finished : false;
      if (f && !finishSeen[i] && h.x > LEN - 2) {
        finishSeen[i] = true;
        finishBurst(i, colors[i] || '#ffd166');
      }
      if (!f) finishSeen[i] = false;
    }

    if (!isFinite(minX)) { minX = 0; maxX = 0; }

    /* 출발선처럼 카메라가 가까이 붙을 때는 배지를 줄여 말을 가리지 않게 한다 */
    const badgeScale = 1.35 * (0.55 + 0.45 * Math.min(1, Math.max(0, (cam.dist - 12) / 26)));
    for (const h of horses) h.badge.scale.set(badgeScale, badgeScale, 1);

    /* 카메라: 말 전체가 화면에 들어오도록 거리 자동 조절.
       가까운 쪽 레인이 화면에서 더 크게 보이므로 그만큼 거리를 더 벌린다. */
    const span = Math.max(0, maxX - minX);
    const center = (minX + maxX) / 2;
    const tanV = Math.tan(camera.fov * Math.PI / 360);
    const tanH = Math.max(0.35, tanV * camera.aspect);
    const pitch = camPitch;
    const cp = Math.cos(pitch);
    const nearZ = trackWidth / 2 + 0.4;              // 가장 가까운 레인 바깥
    const halfSpan = span / 2 + 3.2;                  // 앞뒤 여유(말 몸통 포함)
    let want = (halfSpan / (tanH * 0.94) + nearZ) / cp;
    // 세로로도 가까운 레인의 발이 화면 안에 들어와야 한다
    const tanVfit = Math.tan(camera.fov * Math.PI / 360) * 0.92;
    for (let d = 8; d < 120; d += 1.5) {
      const hh = d * Math.sin(pitch) + 1.1;
      const dz = d * Math.cos(pitch) - nearZ;
      const beta = Math.atan2(hh, Math.max(0.01, dz));
      if (Math.tan(Math.max(0, beta - pitch)) <= tanVfit) break;
      if (d > want) want = d;
    }
    want = Math.max(camMin, Math.min(95, want)) * zoomMul;
    cam.tdist = want;
    cam.tx = center + 1.5;                            // 앞쪽에 여유(말이 달려갈 자리)
    // 멀어질 때는 빠르게(잘리지 않게), 가까워질 때는 천천히
    const kOut = 1 - Math.exp(-Math.min(0.2, dt) * 9);
    const kIn = 1 - Math.exp(-Math.min(0.2, dt) * 1.8);
    cam.dist += (cam.tdist - cam.dist) * (cam.tdist > cam.dist ? kOut : kIn);
    cam.x += (cam.tx - cam.x) * (1 - Math.exp(-Math.min(0.2, dt) * 3.2));

    const sp = Math.sin(pitch);
    camera.position.set(cam.x + cam.dist * 0.05, cam.dist * sp + 1.1, cam.dist * cp);
    camera.lookAt(cam.x, 1.55, 0);

    /* 결승 버스트 진행 */
    for (let i = bursts.length - 1; i >= 0; i--) {
      const b = bursts[i];
      b.t += dt;
      const s = 1 + b.t * 9;
      b.mesh.scale.set(s, s, s);
      b.mat.opacity = Math.max(0, 0.9 - b.t * 1.3);
      if (b.t > 0.9) {
        world.remove(b.mesh);
        b.mesh.geometry.dispose();
        b.mat.dispose();
        bursts.splice(i, 1);
      }
    }

    /* 점수판 %를 60fps로 부드럽게 */
    labelT += dt;
    if (labelT > 0.08) {
      labelT = 0;
      for (let i = 0; i < horses.length; i++) {
        const chip = document.querySelector('.lane[data-team="' + i + '"]');
        if (!chip) continue;
        const pct = Math.max(0, Math.min(100, horses[i].x / LEN * 100));
        const pe = chip.querySelector('.lane-pct');
        if (pe) pe.textContent = Math.round(pct) + '%';
        const bar = chip.querySelector('.lane-bar > i');
        if (bar) bar.style.width = pct.toFixed(1) + '%';
      }
    }

    const tDraw = performance.now();
    renderer.render(scene, camera);
    const dDraw = performance.now() - tDraw;
    updMs = updMs * 0.9 + (tDraw - now) * 0.1;
    drawMs = drawMs * 0.9 + dDraw * 0.1;
  }

  /* --- 캔버스 크기 --- */
  resize();
  requestAnimationFrame(frame);

  /* --- 테스트/디버그용 --- */
  const api = {
    ready: true,
    setCam(o) { if (o.pitch != null) camPitch = o.pitch; if (o.min != null) camMin = o.min; if (o.zoom != null) zoomMul = o.zoom; },
    stats() {
      return {
        fps: Math.round(fps * 10) / 10,
        updateMs: Math.round(updMs * 100) / 100,
        drawMs: Math.round(drawMs * 10) / 10,
        calls: renderer.info.render.calls,
        triangles: renderer.info.render.triangles,
        horses: horses.length,
        dist: Math.round(cam.dist * 10) / 10,
        positions: horses.map(h => Math.round(h.x * 100) / 100),
        speeds: horses.map(h => Math.round(h.speed * 100) / 100),
        legs: horses.map(h => h.legs.map(L => Math.round(L.pivot.rotation.z * 1000) / 1000)),
        badges: horses.map(h => h.badgeKind),
        badgeTextures: horses.map(h => !!h.badgeMat.map),
        title: bannerTitle,
        badgeScreen: horses.map(h => {
          const v = h.badge.getWorldPosition(new THREE.Vector3()).project(camera);
          return [Math.round((v.x * 0.5 + 0.5) * 1000) / 10, Math.round((-v.y * 0.5 + 0.5) * 1000) / 10];
        }),
        gait: horses.length ? Math.round(horses[0].gait * 100) / 100 : 0,
        webgl: renderer.getContext() ? 1 : 0,
        software: software ? 1 : 0,
        pixelRatio: renderer.getPixelRatio(),
        cam: { x: Math.round(camera.position.x * 10) / 10, y: Math.round(camera.position.y * 10) / 10, z: Math.round(camera.position.z * 10) / 10, aspect: Math.round(camera.aspect * 100) / 100, fov: camera.fov },
        screen: horses.map(h => {
          const v = h.group.position.clone().project(camera);
          return [Math.round((v.x * 0.5 + 0.5) * 1000) / 10, Math.round((-v.y * 0.5 + 0.5) * 1000) / 10];
        })
      };
    }
  };
  window.RACE3D = api;
  return api;
}
