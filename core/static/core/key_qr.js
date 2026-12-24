/*
 * QR-Code der eigenen Sicherheitsnummer, im Browser gezeichnet.
 *
 * Der Inhalt ist derselbe wie in der App: 35 Zeichen, vier Blöcke zu acht
 * Hexadezimalzeichen. Deshalb genügt eine feste Form: Version 3 (29 × 29),
 * Fehlerkorrektur M, Byte-Modus, Maske 0.
 */
(() => {
  "use strict";

  const SIZE = 29;
  const DATA_BYTES = 44;
  const ECC_BYTES = 26;
  const SVG = "http://www.w3.org/2000/svg";

  function multiply(x, y) {
    let z = 0;
    for (let i = 7; i >= 0; i -= 1) {
      z = (z << 1) ^ ((z >>> 7) * 0x11d);
      z ^= ((y >>> i) & 1) * x;
    }
    return z;
  }

  function errorCorrection(data) {
    const divisor = new Array(ECC_BYTES).fill(0);
    divisor[ECC_BYTES - 1] = 1;
    let root = 1;
    for (let i = 0; i < ECC_BYTES; i += 1) {
      for (let j = 0; j < ECC_BYTES; j += 1) {
        divisor[j] = multiply(divisor[j], root) ^ (divisor[j + 1] || 0);
      }
      root = multiply(root, 2);
    }
    const result = new Array(ECC_BYTES).fill(0);
    for (const byte of data) {
      const factor = byte ^ result.shift();
      result.push(0);
      divisor.forEach((value, index) => {
        result[index] ^= multiply(value, factor);
      });
    }
    return result;
  }

  function codewords(text) {
    const bytes = new TextEncoder().encode(text);
    if (bytes.length > DATA_BYTES - 2) {
      throw new RangeError("QR");
    }
    const bits = [];
    const push = (value, length) => {
      for (let i = length - 1; i >= 0; i -= 1) {
        bits.push((value >>> i) & 1);
      }
    };
    push(4, 4);
    push(bytes.length, 8);
    bytes.forEach((byte) => push(byte, 8));
    push(0, 4);
    const data = [];
    for (let i = 0; i < bits.length; i += 8) {
      data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
    }
    for (let pad = 0xec; data.length < DATA_BYTES; pad ^= 0xfd) {
      data.push(pad);
    }
    return [...data, ...errorCorrection(data)];
  }

  /** Zeilen aus true (dunkel) und false. */
  function matrix(text) {
    const grid = Array.from({ length: SIZE }, () => new Array(SIZE).fill(false));
    const fixed = Array.from({ length: SIZE }, () => new Array(SIZE).fill(false));
    const set = (x, y, dark) => {
      if (x >= 0 && y >= 0 && x < SIZE && y < SIZE) {
        grid[y][x] = dark;
        fixed[y][x] = true;
      }
    };
    for (let i = 0; i < SIZE; i += 1) {
      set(6, i, i % 2 === 0);
      set(i, 6, i % 2 === 0);
    }
    for (const [cx, cy] of [[3, 3], [SIZE - 4, 3], [3, SIZE - 4]]) {
      for (let dy = -4; dy <= 4; dy += 1) {
        for (let dx = -4; dx <= 4; dx += 1) {
          const ring = Math.max(Math.abs(dx), Math.abs(dy));
          set(cx + dx, cy + dy, ring !== 2 && ring !== 4);
        }
      }
    }
    for (let dy = -2; dy <= 2; dy += 1) {
      for (let dx = -2; dx <= 2; dx += 1) {
        set(22 + dx, 22 + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
      }
    }
    const format = 0x5412; // Fehlerkorrektur M und Maske 0
    const bit = (i) => ((format >>> i) & 1) === 1;
    for (let i = 0; i <= 5; i += 1) set(8, i, bit(i));
    set(8, 7, bit(6));
    set(8, 8, bit(7));
    set(7, 8, bit(8));
    for (let i = 9; i < 15; i += 1) set(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i += 1) set(SIZE - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i += 1) set(8, SIZE - 15 + i, bit(i));
    set(8, SIZE - 8, true);

    const words = codewords(text);
    let index = 0;
    for (let right = SIZE - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let step = 0; step < SIZE; step += 1) {
        const upward = ((right + 1) & 2) === 0;
        const y = upward ? SIZE - 1 - step : step;
        for (const x of [right, right - 1]) {
          if (!fixed[y][x]) {
            const dark = index < words.length * 8 && ((words[index >>> 3] >>> (7 - (index & 7))) & 1) === 1;
            grid[y][x] = dark !== ((x + y) % 2 === 0);
            index += 1;
          }
        }
      }
    }
    return grid;
  }

  /** Zeichnet den Code in ``box``; ``label`` ist der Vorlesetext. */
  function draw(box, text, label) {
    const svg = document.createElementNS(SVG, "svg");
    const total = SIZE + 8;
    svg.setAttribute("viewBox", `0 0 ${total} ${total}`);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", label);
    svg.setAttribute("shape-rendering", "crispEdges");
    const path = document.createElementNS(SVG, "path");
    path.setAttribute(
      "d",
      matrix(text)
        .flatMap((row, y) => row.map((dark, x) => (dark ? `M${x + 4} ${y + 4}h1v1h-1z` : "")))
        .join(""),
    );
    svg.append(path);
    box.replaceChildren(svg);
  }

  if (typeof module === "object" && module.exports) {
    module.exports = { matrix };
  } else {
    window.StaffetaKeyQr = { draw };
  }
})();
