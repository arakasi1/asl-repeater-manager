// The waterfall's picture (#397): draws lines on a canvas that runs across, the newest on top and one pixel high, or for a
// phone (#405) one that runs down, from the lowest frequency on top to the highest, with the newest line at the left and one
// pixel wide. What a line's pixels are is js/web-sdr-lines.js's to say.
//
// Lines wait for the browser to draw its next frame. A tab nobody sees has none, so nothing is drawn there; the lines that
// came meanwhile, as many as fit, are drawn together once it shows again.

// add(levels, settings) puts a line on top; fit() follows the canvas's size on the page; clear() starts an empty picture.
function webSdrPicture(canvas, down = false) {
  const context = canvas.getContext("2d", { alpha: false });
  const waiting = []; // the newest last
  let frame = 0;

  const room = () => (down ? canvas.width : canvas.height); // for lines

  const blank = () => {
    context.fillStyle = getComputedStyle(canvas.parentElement).backgroundColor;
    context.fillRect(0, 0, canvas.width, canvas.height);
  };

  const draw = () => {
    frame = 0;
    const lines = waiting.splice(0);
    const count = lines.length;
    const size = down ? canvas.height : canvas.width;
    const image = down ? context.createImageData(count, size) : context.createImageData(size, count);
    const pixels = new Uint32Array(image.data.buffer);
    lines.reverse().forEach(({ levels, settings }, line) => {
      const colors = webSdrColors(levels, size, settings);
      if (down) for (let at = 0; at < size; at += 1) pixels[at * count + line] = colors[at];
      else pixels.set(colors, line * size);
    });
    context.drawImage(canvas, down ? count : 0, down ? 0 : count);
    context.putImageData(image, 0, 0);
  };

  return {
    add(levels, settings) {
      waiting.push({ levels, settings });
      if (waiting.length > room()) waiting.shift();
      if (waiting.length) frame ||= requestAnimationFrame(draw);
    },
    // Along the band as sharp as the screen is. A line stays one of the page's pixels, so time runs as fast everywhere.
    fit() {
      const width = Math.round(canvas.clientWidth * (down ? 1 : devicePixelRatio));
      const height = Math.round(canvas.clientHeight * (down ? devicePixelRatio : 1));
      if (!width || !height || (width === canvas.width && height === canvas.height)) return;
      const before = document.createElement("canvas");
      Object.assign(before, { width: canvas.width, height: canvas.height });
      before.getContext("2d").drawImage(canvas, 0, 0);
      Object.assign(canvas, { width, height });
      blank();
      context.drawImage(before, 0, 0, down ? before.width : width, down ? height : before.height);
      waiting.splice(0, waiting.length - room());
    },
    clear() {
      cancelAnimationFrame(frame); // there would be nothing to draw
      frame = 0;
      waiting.length = 0;
      blank();
    },
  };
}
