(() => {
  const home = document.querySelector('#home');
  const slides = [...home.querySelectorAll('[data-home-slide]')];
  const titles = slides.map(slide => slide.querySelector('h2'));
  const controls = home.querySelector('.home-controls');
  const previous = controls.querySelector('[data-home-step="-1"]');
  const next = controls.querySelector('[data-home-step="1"]');
  const status = controls.querySelector('.home-slide-status');
  let current = 0;

  function showSlide(index) {
    slides.forEach((slide, position) => {
      slide.hidden = position !== index;
    });
    current = index;
    previous.setAttribute('aria-disabled', String(index === 0));
    next.setAttribute('aria-disabled', String(index === slides.length - 1));
    status.textContent = `Slide ${index + 1} di ${slides.length}: ${titles[index].textContent}`;
  }

  function move(step) {
    const index = current + step;
    if (index >= 0 && index < slides.length) showSlide(index);
  }

  previous.addEventListener('click', () => move(-1));
  next.addEventListener('click', () => move(1));
  controls.addEventListener('keydown', (event) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault();
      move(event.key === 'ArrowLeft' ? -1 : 1);
    }
  });

  function slideForHash(hash) {
    return titles.findIndex(title => `#${title.id}` === hash);
  }

  for (const link of home.querySelectorAll('.home-toc a')) {
    const index = slideForHash(link.hash);
    if (index < 0) continue;
    link.addEventListener('click', (event) => {
      if (event.button !== 0 || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      showSlide(index);
      titles[index].focus();
    });
  }

  window.addEventListener('hashchange', () => {
    const index = slideForHash(window.location.hash);
    if (index >= 0) showSlide(index);
  });

  showSlide(Math.max(0, slideForHash(window.location.hash)));
  controls.hidden = false;
})();