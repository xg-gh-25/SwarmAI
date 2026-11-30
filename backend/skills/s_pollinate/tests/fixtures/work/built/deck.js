// Builds the slides when the page loads, into the shadow root of <deck-view>, the way slide
// tools export them: no <section> in deck.html, image paths in JavaScript strings, and only
// the active slide shown.
const SLIDES = [
  { title: 'Alpha', body: 'Built by a script', image: 'assets/photo.png', tone: '#f4efe6' },
  { title: 'Bravo', body: 'Inside a shadow root', texture: 'assets/' + 'texture.png', tone: '#e6eef4' },
  { title: 'Charlie', body: 'A picture named in a string', image: ['assets', 'photo.png'].join('/'), tone: '#eef4e6' },
];

class DeckView extends HTMLElement {
  connectedCallback() {
    const root = this.attachShadow({ mode: 'open' });
    const style = document.createElement('style');
    style.textContent = `
      :host { display: block; position: relative; width: 640px; height: 360px; overflow: hidden; }
      section { position: absolute; inset: 0; display: none; box-sizing: border-box; padding: 32px;
                flex-direction: column; gap: 12px; color: #222;
                font-family: 'Pollinate Test Blocks', sans-serif; }
      section.active { display: flex; }
      h1 { margin: 0; font-size: 44px; color: #c0392b; letter-spacing: 1px; }
      p { margin: 0; font: 20px/1.4 sans-serif; }
      img { width: 160px; height: 90px; object-fit: cover; border: 4px solid #333; border-radius: 8px; }
      .badge::before { content: '#'; color: #2980b9; font-weight: bold; margin-right: 4px; }
      .band { height: 12px; background: linear-gradient(90deg, #c0392b, #2980b9); }
      .texture { width: 200px; height: 100px; background-size: cover; }
    `;
    root.appendChild(style);
    SLIDES.forEach((s, i) => {
      const sec = document.createElement('section');
      sec.style.background = s.tone;
      if (i === 0) sec.classList.add('active');
      sec.innerHTML = `<h1>${s.title}</h1><div class="band"></div><p class="badge">${s.body}</p>`;
      if (s.image) {
        const img = document.createElement('img');
        img.src = s.image;
        sec.appendChild(img);
      }
      if (s.texture) {
        const div = document.createElement('div');
        div.className = 'texture';
        div.style.backgroundImage = `url('${s.texture}')`;
        sec.appendChild(div);
      }
      root.appendChild(sec);
    });
  }
}

customElements.define('deck-view', DeckView);
