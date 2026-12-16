import {api} from './api.js';
import {t} from './i18n.js';
import {toast, showDialog} from './ui.js';

const EDITABLE = new Set(['.jpg', '.jpeg', '.png', '.webp']);
const EXTENSIONS = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'};

export function canEditPhoto(entry) {
  return entry.preview === 'image' && EDITABLE.has(entry.extension);
}

export class PhotoEditor {
  constructor({onSaved}) {
    this.dialog = document.querySelector('#photo-dialog');
    this.canvas = document.querySelector('#photo-canvas');
    this.stage = document.querySelector('#photo-stage');
    this.cropBox = document.querySelector('#crop-box');
    this.onSaved = onSaved;
    this.rotation = 0;
    this.cropMode = false;
    this.selection = null;
    this.gesture = null;
    this.source = document.createElement('canvas');
    this.bind();
  }

  bind() {
    document.querySelectorAll('[data-photo-action]').forEach(button => button.addEventListener('click', () => {
      const action = button.dataset.photoAction;
      if (action === 'left' || action === 'right') this.rotate(action === 'left' ? -90 : 90);
      else if (action === 'crop') this.toggleCrop();
      else if (action === 'reset') this.open(this.entry);
    }));
    document.querySelector('#photo-aspect').addEventListener('change', () => { if (this.selection) this.applyAspect(); this.drawOverlay(); });
    document.querySelector('#photo-quality').addEventListener('input', event => {
      document.querySelector('#photo-quality-value').textContent = `${Math.round(event.target.value * 100)}%`;
    });
    document.querySelector('#photo-save').addEventListener('click', () => this.save());
    this.stage.addEventListener('pointerdown', event => this.pointerDown(event));
    this.stage.addEventListener('pointermove', event => this.pointerMove(event));
    this.stage.addEventListener('pointerup', event => this.pointerUp(event));
    this.stage.addEventListener('pointercancel', () => { this.gesture = null; });
  }

  open(entry) {
    this.entry = entry;
    this.rotation = 0;
    this.cropMode = false;
    this.selection = null;
    this.gesture = null;
    document.querySelector('#photo-name').textContent = entry.name;
    document.querySelector('#photo-save').disabled = true;
    document.querySelector('#photo-loading').hidden = false;
    document.querySelector('#photo-crop-toggle').classList.remove('active');
    document.querySelector('#photo-format').value = entry.extension === '.png' ? 'image/png' : entry.extension === '.webp' ? 'image/webp' : 'image/jpeg';
    this.drawOverlay();
    if (!this.dialog.open) showDialog(this.dialog);
    const image = new Image();
    image.onload = () => { this.image = image; this.draw(); document.querySelector('#photo-save').disabled = false; document.querySelector('#photo-loading').hidden = true; };
    image.onerror = () => { toast(t('The browser cannot open this kind of picture.'), {error: true}); this.dialog.close(); };
    image.src = api.previewUrl(entry);
  }

  draw() {
    const rotated = this.rotation % 180 !== 0;
    const rawWidth = rotated ? this.image.naturalHeight : this.image.naturalWidth;
    const rawHeight = rotated ? this.image.naturalWidth : this.image.naturalHeight;
    const scale = Math.min(1, 8000 / Math.max(rawWidth, rawHeight));
    const width = Math.max(1, Math.round(rawWidth * scale));
    const height = Math.max(1, Math.round(rawHeight * scale));
    this.source.width = this.canvas.width = width;
    this.source.height = this.canvas.height = height;
    const context = this.source.getContext('2d');
    context.save();
    context.translate(width / 2, height / 2);
    context.rotate(this.rotation * Math.PI / 180);
    context.scale(scale, scale);
    context.drawImage(this.image, -this.image.naturalWidth / 2, -this.image.naturalHeight / 2);
    context.restore();
    this.canvas.getContext('2d').drawImage(this.source, 0, 0);
    document.querySelector('#photo-dimensions').textContent = t`${width} × ${height} px${scale < 1 ? t(' · made smaller for safe editing') : ''}`;
    this.selection = null;
    this.drawOverlay();
  }

  rotate(degrees) {
    this.rotation = (this.rotation + degrees + 360) % 360;
    this.cropMode = false;
    document.querySelector('#photo-crop-toggle').classList.remove('active');
    this.draw();
  }

  toggleCrop() {
    this.cropMode = !this.cropMode;
    document.querySelector('#photo-crop-toggle').classList.toggle('active', this.cropMode);
    if (this.cropMode && !this.selection) this.selection = {x: .1, y: .1, w: .8, h: .8};
    if (this.selection) this.applyAspect();
    this.drawOverlay();
  }

  applyAspect() {
    const ratio = Number(document.querySelector('#photo-aspect').value);
    if (!ratio || !this.selection) return;
    const selection = this.selection;
    const centerX = selection.x + selection.w / 2;
    const centerY = selection.y + selection.h / 2;
    selection.h = selection.w * this.canvas.width / (ratio * this.canvas.height);
    if (selection.h > 1) {
      selection.h = 1;
      selection.w = ratio * this.canvas.height / this.canvas.width;
    }
    selection.x = Math.max(0, Math.min(1 - selection.w, centerX - selection.w / 2));
    selection.y = Math.max(0, Math.min(1 - selection.h, centerY - selection.h / 2));
  }

  drawOverlay() {
    this.cropBox.hidden = !this.cropMode || !this.selection;
    if (!this.selection) return;
    const {x, y, w, h} = this.selection;
    Object.assign(this.cropBox.style, {left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%`});
  }

  point(event) {
    const rectangle = this.canvas.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(1, (event.clientX - rectangle.left) / rectangle.width)),
      y: Math.max(0, Math.min(1, (event.clientY - rectangle.top) / rectangle.height)),
    };
  }

  pointerDown(event) {
    if (!this.cropMode) return;
    event.preventDefault();
    const point = this.point(event);
    const corner = event.target.dataset.corner;
    const inside = this.selection && point.x >= this.selection.x && point.x <= this.selection.x + this.selection.w && point.y >= this.selection.y && point.y <= this.selection.y + this.selection.h;
    const mode = corner || (inside ? 'move' : 'create');
    this.gesture = {mode, point, original: this.selection ? {...this.selection} : null};
    if (mode === 'create') this.selection = {x: point.x, y: point.y, w: 0, h: 0};
    this.stage.setPointerCapture(event.pointerId);
  }

  pointerMove(event) {
    if (!this.gesture) return;
    const point = this.point(event);
    const {mode, point: start, original} = this.gesture;
    const dx = point.x - start.x;
    const dy = point.y - start.y;
    if (mode === 'create') {
      this.selection = {x: Math.min(start.x, point.x), y: Math.min(start.y, point.y), w: Math.abs(dx), h: Math.abs(dy)};
    } else if (mode === 'move') {
      this.selection = {...original, x: Math.max(0, Math.min(1 - original.w, original.x + dx)), y: Math.max(0, Math.min(1 - original.h, original.y + dy))};
    } else {
      const right = original.x + original.w;
      const bottom = original.y + original.h;
      let x = original.x, y = original.y, w = original.w, h = original.h;
      if (mode.includes('w')) { x = Math.min(point.x, right - .02); w = right - x; }
      if (mode.includes('e')) w = Math.max(.02, point.x - original.x);
      if (mode.includes('n')) { y = Math.min(point.y, bottom - .02); h = bottom - y; }
      if (mode.includes('s')) h = Math.max(.02, point.y - original.y);
      this.selection = {x, y, w, h};
    }
    this.drawOverlay();
  }

  pointerUp(event) {
    if (this.gesture && this.selection && this.selection.w < .02) this.selection.w = .02;
    if (this.gesture && this.selection && this.selection.h < .02) this.selection.h = .02;
    this.gesture = null;
    if (this.selection) this.applyAspect();
    if (this.stage.hasPointerCapture(event.pointerId)) this.stage.releasePointerCapture(event.pointerId);
    this.drawOverlay();
  }

  async blob() {
    const output = document.createElement('canvas');
    if (this.cropMode && this.selection) {
      const x = Math.round(this.selection.x * this.source.width);
      const y = Math.round(this.selection.y * this.source.height);
      const width = Math.max(1, Math.round(this.selection.w * this.source.width));
      const height = Math.max(1, Math.round(this.selection.h * this.source.height));
      output.width = width; output.height = height;
      output.getContext('2d').drawImage(this.source, x, y, width, height, 0, 0, width, height);
    } else {
      output.width = this.source.width; output.height = this.source.height;
      output.getContext('2d').drawImage(this.source, 0, 0);
    }
    const format = document.querySelector('#photo-format').value;
    if (format === 'image/jpeg') {
      const context = output.getContext('2d');
      context.globalCompositeOperation = 'destination-over';
      context.fillStyle = '#fff'; context.fillRect(0, 0, output.width, output.height);
    }
    const quality = Number(document.querySelector('#photo-quality').value);
    return new Promise((resolve, reject) => output.toBlob(blob => blob ? resolve(blob) : reject(new Error(t('The picture could not be written.'))), format, quality));
  }

  async save() {
    if (this.saving) return;
    this.saving = true;
    document.querySelector('#photo-save').disabled = true;
    try {
      const blob = await this.blob();
      const format = document.querySelector('#photo-format').value;
      const extension = EXTENSIONS[format];
      const parent = this.entry.path.split('/').slice(0, -1).join('/');
      const name = `${this.entry.name.replace(/\.[^.]+$/, '')} - ${t('edited')}.${extension}`;
      const saved = await api.upload(this.entry.root, parent, blob, {name, conflict: 'keep'});
      toast(t`${saved.name} saved; the original is unchanged.`);
      this.dialog.close();
      await this.onSaved();
    } catch (error) { toast(error.message, {error: true}); } finally { this.saving = false; document.querySelector('#photo-save').disabled = false; }
  }
}
