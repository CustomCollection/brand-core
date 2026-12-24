/**
 * Offscreen canvas utility to auto-trim invisible transparent padding around
 * uploaded, AI-generated, and saved design assets so Fabric.js selection handles,
 * physical inch dimensions, live pricing, and 300 DPI export hug visible pixels only.
 */

function loadHtmlImage(src, allowCacheBust = true) {
  return new Promise((resolve, reject) => {
    if (!src) {
      reject(new Error('Missing image source'));
      return;
    }

    const attempt = (url, canRetry) => {
      const img = new Image();
      if (!url.startsWith('data:') && !url.startsWith('blob:')) {
        img.crossOrigin = 'anonymous';
      }
      img.onload = () => {
        if (img.naturalWidth > 0 && img.naturalHeight > 0) {
          resolve(img);
        } else {
          reject(new Error('Image loaded with 0x0 dimensions'));
        }
      };
      img.onerror = () => {
        if (canRetry && allowCacheBust && !url.startsWith('data:') && !url.startsWith('blob:')) {
          const sep = url.includes('?') ? '&' : '?';
          attempt(`${url}${sep}_cb=${Date.now()}`, false);
          return;
        }
        reject(new Error(`Failed to load image for trimming: ${src}`));
      };
      img.src = url;
    };

    attempt(src, true);
  });
}

function canvasToPngBlob(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob);
      else reject(new Error('Failed to encode trimmed PNG'));
    }, 'image/png');
  });
}

/**
 * Scan alpha channel (> alphaThreshold) and crop empty transparent margins.
 * Safety guards:
 *   - Fully transparent images return `wasTrimmed: false` cleanly (never 0x0).
 *   - Solid/opaque backgrounds or <2px edge margins return `wasTrimmed: false`.
 */
export async function trimTransparentBounds(
  source,
  { alphaThreshold = 10, filename = 'artwork.png' } = {}
) {
  let objectUrl = null;
  let srcUrl = '';
  let resolvedName = filename;
  let mimeType = 'image/png';

  if (typeof File !== 'undefined' && source instanceof File) {
    resolvedName = source.name || filename;
    mimeType = source.type || 'image/png';
    // Skip vector SVGs so we preserve crisp vector scalability
    if (mimeType === 'image/svg+xml' || resolvedName.toLowerCase().endsWith('.svg')) {
      return { wasTrimmed: false, width: 0, height: 0, minX: 0, minY: 0, file: source, blob: source };
    }
    objectUrl = URL.createObjectURL(source);
    srcUrl = objectUrl;
  } else if (typeof Blob !== 'undefined' && source instanceof Blob) {
    mimeType = source.type || 'image/png';
    objectUrl = URL.createObjectURL(source);
    srcUrl = objectUrl;
  } else {
    srcUrl = String(source || '');
  }

  try {
    const img = await loadHtmlImage(srcUrl);
    const natW = img.naturalWidth || img.width;
    const natH = img.naturalHeight || img.height;

    const workCanvas = document.createElement('canvas');
    workCanvas.width = natW;
    workCanvas.height = natH;
    const ctx = workCanvas.getContext('2d', { willReadFrequently: true });
    if (!ctx) {
      return { wasTrimmed: false, width: natW, height: natH, minX: 0, minY: 0, originalWidth: natW, originalHeight: natH };
    }

    ctx.drawImage(img, 0, 0, natW, natH);
    const { data } = ctx.getImageData(0, 0, natW, natH);

    let minX = natW;
    let minY = natH;
    let maxX = -1;
    let maxY = -1;

    for (let y = 0; y < natH; y++) {
      const rowOffset = y * natW * 4;
      for (let x = 0; x < natW; x++) {
        const alpha = data[rowOffset + x * 4 + 3];
        if (alpha > alphaThreshold) {
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }

    // Guard against fully transparent image
    if (maxX < minX || maxY < minY) {
      return {
        wasTrimmed: false,
        width: natW,
        height: natH,
        minX: 0,
        minY: 0,
        originalWidth: natW,
        originalHeight: natH,
      };
    }

    const trimW = maxX - minX + 1;
    const trimH = maxY - minY + 1;

    // Guard against solid backgrounds or negligible (< 2px) borders
    if (minX <= 1 && minY <= 1 && natW - 1 - maxX <= 1 && natH - 1 - maxY <= 1) {
      return {
        wasTrimmed: false,
        width: natW,
        height: natH,
        minX: 0,
        minY: 0,
        originalWidth: natW,
        originalHeight: natH,
      };
    }

    const outCanvas = document.createElement('canvas');
    outCanvas.width = trimW;
    outCanvas.height = trimH;
    const outCtx = outCanvas.getContext('2d');
    outCtx.drawImage(workCanvas, minX, minY, trimW, trimH, 0, 0, trimW, trimH);

    const blob = await canvasToPngBlob(outCanvas);
    const stem = resolvedName.replace(/\.[^.]+$/, '') || 'artwork';
    const trimmedFile = new File([blob], `${stem}_trimmed.png`, { type: 'image/png' });

    return {
      wasTrimmed: true,
      width: trimW,
      height: trimH,
      minX,
      minY,
      originalWidth: natW,
      originalHeight: natH,
      blob,
      file: trimmedFile,
    };
  } finally {
    if (objectUrl) {
      URL.revokeObjectURL(objectUrl);
    }
  }
}
