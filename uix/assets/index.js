(() => {
  const home = document.querySelector('#home');
  const slides = [...home.querySelectorAll('[data-home-slide]')];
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
    status.textContent = `Slide ${index + 1} di ${slides.length}: ${slides[index].querySelector('h2').textContent}`;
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

  showSlide(0);
  controls.hidden = false;
})();