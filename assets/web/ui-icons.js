(() => {
  const paths = {
    widget: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
    plus: 'M12 5v14M5 12h14',
    calendar: 'M7 3.5v4m10-4v4M4 10h16M7 21h10a3 3 0 0 0 3-3V8a3 3 0 0 0-3-3H7a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3ZM8 14h2m4 0h2m-8 3h2',
    sun: 'M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4m-12.8 0L7 17M17 7l1.4-1.4M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
    bell: 'M18 9a6 6 0 0 0-12 0v3a5 5 0 0 1-1.5 3.5l-.3.3a.7.7 0 0 0 .5 1.2h14.6a.7.7 0 0 0 .5-1.2l-.3-.3A5 5 0 0 1 18 12ZM10 20a2.5 2.5 0 0 0 4 0',
    check: 'm5.5 12 4.2 4.2 8.8-9',
    done: 'M7 4h10a3 3 0 0 1 3 3v10a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3Zm1.5 8 2.5 2.5 4.5-5',
    settings: 'M5 6h5m4 0h5M5 12h9m4 0h1M5 18h2m4 0h8M10 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0Zm4 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0Zm-7 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0Z',
    search: 'M16 10.5a5.5 5.5 0 1 1-11 0 5.5 5.5 0 0 1 11 0ZM15 15l4 4',
    left: 'm14.5 6-6 6 6 6',
    right: 'm9.5 6 6 6-6 6',
    down: 'm6 9.5 6 6 6-6',
    close: 'm6 6 12 12M18 6 6 18',
    clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v5l3 2',
    arrow: 'M7 17 17 7M7 7h10v10',
    chart: 'M5 19V5m0 14h14M9 15v-3m4 3V8m4 7v-5',
    timer: 'M10 3h4m-2 5v5l3 2m5-2a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z',
    globe: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM3 12h18M12 3c4 4 4 14 0 18m0-18c-4 4-4 14 0 18',
    mail: 'M6 5h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM4.5 7l6.3 5a2 2 0 0 0 2.4 0l6.3-5',
    import: 'M12 3v11m-4-4 4 4 4-4M5 15v4a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-4',
    file: 'M13 4H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V10Zm0 0v6h6M8 14h8m-8 3h5',
    paste: 'M9 4H8a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-1M9 3.5h6a.5.5 0 0 1 .5.5v1a.5.5 0 0 1-.5.5H9a.5.5 0 0 1-.5-.5V4a.5.5 0 0 1 .5-.5ZM8.5 11h7m-7 3.5h7m-7 3.5h4',
    activity: 'M21 12h-4l-3 7-7-14-3 7H3',
    flag: 'M5 21V4M5 4h13v10H5Z',
    pin: 'M9 4h6M10 4v5l-3 4h10l-3-4V4M12 13v7',
    refresh: 'M19.5 10a7.7 7.7 0 1 0 .2 4m0-9v5h-5',
  };
  const dots = '<circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/>';
  function icon(name) {
    const shape = name === 'more' ? '<g fill="currentColor" stroke="none">' + dots + '</g>' :
      paths[name] ? '<path d="' + paths[name] + '"/>' : '';
    return '<svg class="ui-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + shape + '</svg>';
  }
  window.NanqiIcons = Object.freeze({ icon });
  document.querySelectorAll('[data-icon]').forEach(slot => {
    slot.innerHTML = icon(slot.dataset.icon);
  });
})();
