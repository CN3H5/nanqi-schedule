// 仅软件合成模式。大面积半透明 CSS 渐变每次重绘都要逐像素混合。
// 用小纹理保留玻璃高光和透明度。文字、图标、描边仍按显示器的原始分辨率绘制。
(() => {
  if (window.nanqiRenderMode !== 'software') return;
  const root = document.documentElement;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 96;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  function texture(colors, dark, aspect) {
    const size = canvas.width;
    ctx.clearRect(0, 0, size, size);
    for (const color of colors) {
      ctx.fillStyle = color;
      ctx.fillRect(0, 0, size, size);
    }
    if (!aspect) return 'url(' + canvas.toDataURL() + ')';
    // CSS 142° 线性渐变在给定长宽比下投影到单位正方形。
    const x = Math.sin(142 * Math.PI / 180) * aspect;
    const y = -Math.cos(142 * Math.PI / 180);
    const scale = size * (x + y) / (x * x + y * y);
    const sheen = ctx.createLinearGradient(0, 0, x * scale, y * scale);
    sheen.addColorStop(0, dark ? 'rgba(255,255,255,.12)' : 'rgba(255,255,255,.58)');
    sheen.addColorStop(dark ? .36 : .34, dark ? 'rgba(255,255,255,.04)' : 'rgba(255,255,255,.16)');
    sheen.addColorStop(dark ? .64 : .62, 'rgba(255,255,255,0)');
    ctx.fillStyle = sheen;
    ctx.fillRect(0, 0, size, size);
    return 'url(' + canvas.toDataURL() + ')';
  }

  const cache = new Map();
  const sheet = document.createElement('style');
  document.head.append(sheet);
  function update() {
    const theme = root.dataset.theme || 'light';
    if (!cache.has(theme)) {
      const css = getComputedStyle(root);
      const [surface, layer, chip, line] = ['--surface', '--surface-2', '--chip', '--line-soft'].map(k => css.getPropertyValue(k).trim());
      const dark = theme === 'dark';
      const image = (layers, ratio) => 'background-image:' + texture(layers, dark, ratio) + ';background-size:100% 100%';
      const flat = layers => image(layers, 0);
      const cards = image([chip, chip, layer], .75);
      cache.set(theme, `
        html.software :is(.week-column,.weekday-row,.month-grid .day-cell:not(.selected)) { ${flat([chip])} }
        html.software .month-grid .day-cell:not(.selected):is(:nth-child(7n),:nth-child(7n-1)) { ${flat([line,chip])} }
        html.software .week-header { ${flat([layer,chip])} }
        html.software :is(.week-header > span:first-child,.time-labels) { ${flat([layer])} }
        html.software .planner { ${image([layer], 1.15)} }
        html.software :is(.day-panel-inner,.week-focus) { ${image([layer], .65)} }
        html.software :is(.board-column,.quadrant),
        html.software[data-theme=glass] .list-view { ${cards} }
        html.software .sidebar:not(.glass-gl) { ${image([], .3)} }
        html.software :is(.agenda-item,.import-choice,.stats-card,.mini-calendar,.stat-card) { ${image([], 3)} }
        html.software dialog:not(.glass-gl):not(.task-action-dialog) {
          ${image(dark ? [surface, surface] : [surface], .9)}
        }
      `);
    }
    sheet.textContent = cache.get(theme);
  }
  new MutationObserver(update).observe(root, {attributes:true, attributeFilter:['data-theme']});
  if (root.dataset.theme) update();
})();
