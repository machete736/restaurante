// Avisos sonoros generados con Web Audio (sin archivos de audio).
// Los navegadores solo dejan sonar después de un toque del usuario: el primer toque "desbloquea" el audio.
(() => {
  let ctx;
  const desbloquear = () => {
    try {
      ctx ??= new (window.AudioContext || window.webkitAudioContext)();
      if (ctx.state === 'suspended') ctx.resume();
    } catch {}
    document.dispatchEvent(new Event('sonido-listo'));
  };
  ['pointerdown', 'keydown'].forEach(ev => document.addEventListener(ev, desbloquear, { once: false, passive: true }));

  const tono = (frecuencia, inicio, duracion, volumen = 0.35) => {
    const osc = ctx.createOscillator(), gan = ctx.createGain();
    osc.type = 'sine';
    osc.frequency.value = frecuencia;
    gan.gain.setValueAtTime(0, ctx.currentTime + inicio);
    gan.gain.linearRampToValueAtTime(volumen, ctx.currentTime + inicio + 0.02);
    gan.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + inicio + duracion);
    osc.connect(gan).connect(ctx.destination);
    osc.start(ctx.currentTime + inicio);
    osc.stop(ctx.currentTime + inicio + duracion + 0.05);
  };

  const MELODIAS = {
    // Campana de cocina: tres notas subiendo, dos veces.
    pedido: [[880, 0, .25], [1175, .18, .25], [1568, .36, .45], [880, .9, .25], [1175, 1.08, .25], [1568, 1.26, .5]],
    // "Ding-dong" suave para el mesero.
    listo: [[1319, 0, .35], [988, .25, .5]],
  };

  window.sonidoActivo = () => !!ctx && ctx.state === 'running';
  window.sonar = (tipo = 'pedido') => {
    navigator.vibrate?.(tipo === 'pedido' ? [200, 100, 200] : 150);
    if (!window.sonidoActivo()) return false;
    MELODIAS[tipo].forEach(([f, i, d]) => tono(f, i, d));
    return true;
  };
})();
