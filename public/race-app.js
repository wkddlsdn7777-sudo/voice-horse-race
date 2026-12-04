/* 3D 경마장 + 효과음 로더 (모듈 진입점) */
import { start } from './race3d.js';
import { RaceAudio } from './race-audio.js';

const audio = new RaceAudio();
window.RaceAudio = audio;

/* 브라우저 자동재생 정책: 사용자가 화면을 처음 누를 때 AudioContext를 만든다 */
function unlock() { audio.unlock(); }
window.addEventListener('pointerdown', unlock, { once: true, capture: true });
window.addEventListener('keydown', unlock, { once: true, capture: true });

function boot() {
  const canvas = document.getElementById('gl');
  if (!canvas) return;
  try {
    start(canvas);
    document.body.classList.add('has3d');
  } catch (e) {
    window.RACE_3D_ERR = String((e && e.message) || e);
    document.body.classList.add('no3d');
    const note = document.getElementById('sceneNote');
    if (note) note.classList.remove('hidden');
    if (window.console) console.warn('[3d] 사용할 수 없어 순위판으로 진행합니다:', e);
  }
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
else boot();
