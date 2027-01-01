// The waterfall's picture (#397): draws lines on a canvas that runs across, the newest on top and one pixel high.
// What a line's pixels are is js/web-sdr-lines.js's to say.
//
// Lines wait for the browser to draw its next frame. A tab nobody sees has none, so nothing is drawn there; the lines that
// came meanwhile, as many as fit, are drawn together once it shows again.

// add(levels, settings) puts a line on top; fit() follows the canvas's size on the page; clear() starts an empty picture.
function webSdrPicture(canvas) {
  const context = canvas.getContext("2d", { alpha: false });
  const waiting = []; // the newest last
  let frame = 0;

  const blank = () => {
    context.fillStyle = getComputedStyle(canvas.parentElement).backgroundColor;
    context.fillRect(0, 0, canvas.width, canvas.height);
  };

  const draw = () => {
    frame = 0;
    const { width } = canvas;
    const lines = waiting.splice(0);
    const image = context.createImageData(width, lines.length);
    const pixels = new Uint32Array(image.data.buffer);
    lines.reverse().forEach(({ levels, settings }, row) => pixels.set(webSdrColors(levels, width, settings), row * width));
    context.drawImage(canvas, 0, lines.length);
    context.putImageData(image, 0, 0);
  };

  return {
    add(levels, settings) {
      waiting.push({ levels, settings });
      if (waiting.length > canvas.height) waiting.shift();
      if (waiting.length) frame ||= requestAnimationFrame(draw);
    },
    // As sharp across as the screen is. Down, a line stays one of the page's pixels, so time runs as fast everywhere.
    fit() {
      const width = Math.round(canvas.clientWidth * devicePixelRatio);
      const height = canvas.clientHeight;
      if (!width || !height || (width === canvas.width && height === canvas.height)) return;
      const before = document.createElement("canvas");
      Object.assign(before, { width: canvas.width, height: canvas.height });
      before.getContext("2d").drawImage(canvas, 0, 0);
      Object.assign(canvas, { width, height });
      blank();
      context.drawImage(before, 0, 0, width, before.height);
      waiting.splice(0, waiting.length - height);
    },
    clear() {
      cancelAnimationFrame(frame); // there would be nothing to draw
      frame = 0;
      waiting.length = 0;
      blank();
    },
  };
}
