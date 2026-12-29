#!/usr/bin/env node
/*
 * Gera o icone do WayGym (W amarelo sobre grafite) em PNG.
 *
 * O PNG nao vai no repositorio: este script roda no
 * postinstall e no workflow do APK, antes do prebuild, e
 * escreve app/assets/icon.png, adaptive-icon.png,
 * splash-icon.png e favicon.png. Sem dependencia nova: o PNG
 * e montado com o zlib do proprio Node.
 */
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const TAMANHO = 1024;
const DESTINO = path.join(__dirname, '..', 'assets');

const GRAFITE_ESCURO = [6, 6, 7, 255];
const GRAFITE_CLARO = [32, 32, 39, 255];
const AMARELO = [255, 208, 0, 255];
const AMARELO_CLARO = [255, 217, 77, 255];
const TRANSPARENTE = [0, 0, 0, 0];

function misturar(base, cor, alfa) {
  const a = Math.max(0, Math.min(1, alfa));
  return [
    Math.round(base[0] + (cor[0] - base[0]) * a),
    Math.round(base[1] + (cor[1] - base[1]) * a),
    Math.round(base[2] + (cor[2] - base[2]) * a),
    Math.round(base[3] + (cor[3] - base[3]) * a),
  ];
}

function distanciaSegmento(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const comprimento2 = dx * dx + dy * dy;
  const t = comprimento2 === 0
    ? 0
    : Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / comprimento2));
  const x = x1 + t * dx;
  const y = y1 + t * dy;
  return Math.hypot(px - x, py - y);
}

function cobertura(distancia, espessura) {
  // Borda suave de ~2px no tamanho final (anti-alias).
  const borda = 2 / TAMANHO;
  if (distancia <= espessura - borda) return 1;
  if (distancia >= espessura + borda) return 0;
  return (espessura + borda - distancia) / (2 * borda);
}

function desenharW(pixel, x, y, pontos, espessura, cor) {
  let menor = Infinity;
  for (let i = 0; i < pontos.length - 1; i += 1) {
    menor = Math.min(
      menor,
      distanciaSegmento(
        x, y,
        pontos[i][0], pontos[i][1],
        pontos[i + 1][0], pontos[i + 1][1],
      ),
    );
  }
  const alfa = cobertura(menor, espessura);
  return alfa > 0 ? misturar(pixel, cor, alfa) : pixel;
}

function desenharAnel(pixel, x, y, raioX, raioY, espessura, alfaMaximo) {
  const normalizado = Math.hypot((x - 0.5) / raioX, (y - 0.5) / raioY);
  const distancia = Math.abs(normalizado - 1) * Math.min(raioX, raioY);
  const alfa = cobertura(distancia, espessura) * alfaMaximo;
  return alfa > 0 ? misturar(pixel, AMARELO, alfa) : pixel;
}


function desenharAnelRotacionado(pixel, x, y, raioX, raioY, angulo, espessura, alfaMaximo) {
  const dx = x - 0.5;
  const dy = y - 0.5;
  const cos = Math.cos(angulo);
  const sen = Math.sin(angulo);
  const rx = dx * cos + dy * sen;
  const ry = -dx * sen + dy * cos;
  const normalizado = Math.hypot(rx / raioX, ry / raioY);
  const distancia = Math.abs(normalizado - 1) * Math.min(raioX, raioY);
  const alfa = cobertura(distancia, espessura) * alfaMaximo;
  return alfa > 0 ? misturar(pixel, AMARELO, alfa) : pixel;
}

function distanciaPlaca(x, y, metade, raio) {
  const qx = Math.abs(x - 0.5) - (metade - raio);
  const qy = Math.abs(y - 0.5) - (metade - raio);
  const fora = Math.hypot(Math.max(qx, 0), Math.max(qy, 0));
  const dentro = Math.min(Math.max(qx, qy), 0);
  return fora + dentro - raio;
}

function desenharPlaca(pixel, x, y, metade, raio) {
  const distancia = distanciaPlaca(x, y, metade, raio);
  const preenchimento = cobertura(distancia, 0);
  if (preenchimento > 0) {
    const luz = Math.max(0, 1 - Math.hypot(x - 0.38, y - 0.3) / 0.72);
    let placa = misturar([13, 13, 16, 255], [38, 38, 46, 255], luz * 0.72);
    placa = misturar(placa, AMARELO, luz * luz * 0.08);
    pixel = misturar(pixel, placa, preenchimento);
  }
  const borda = cobertura(Math.abs(distancia), 0.006);
  if (borda > 0) pixel = misturar(pixel, AMARELO, borda * 0.92);
  const brilhoInterno = cobertura(Math.abs(distancia + 0.018), 0.0025);
  if (brilhoInterno > 0) pixel = misturar(pixel, AMARELO_CLARO, brilhoInterno * 0.28);
  return pixel;
}

function pixelIcone(x, y) {
  const diagonal = (x + y) / 2;
  let pixel = misturar(GRAFITE_ESCURO, GRAFITE_CLARO, diagonal);
  const brilho = Math.max(0, 1 - Math.hypot(x - 0.5, y - 0.4) / 0.66);
  pixel = misturar(pixel, AMARELO, brilho * brilho * 0.16);
  // Orbitas ovais cruzadas, como os aneis da abertura.
  pixel = desenharAnelRotacionado(pixel, x, y, 0.46, 0.21, -0.42, 0.004, 0.5);
  pixel = desenharAnelRotacionado(pixel, x, y, 0.46, 0.21, 0.42, 0.0035, 0.34);
  pixel = desenharAnelRotacionado(pixel, x, y, 0.4, 0.32, 0.08, 0.003, 0.2);
  // Placa grafite arredondada com borda amarela: o W ganha
  // presenca e leitura mesmo no tamanho pequeno do menu.
  pixel = desenharPlaca(pixel, x, y, 0.335, 0.105);
  const pontos = [
    [0.245, 0.315],
    [0.37, 0.705],
    [0.5, 0.43],
    [0.63, 0.705],
    [0.755, 0.315],
  ];
  const sombraPontos = pontos.map(([px, py]) => [px, py + 0.02]);
  pixel = desenharW(pixel, x, y, sombraPontos, 0.05, [0, 0, 0, 255]);
  const corW = misturar(AMARELO, AMARELO_CLARO, 1 - y);
  pixel = desenharW(pixel, x, y, pontos, 0.048, corW);
  return pixel;
}

function pixelAdaptativo(x, y) {
  // Foreground do icone adaptativo: transparente e com o W
  // dentro da zona segura (o Android recorta as bordas).
  let pixel = TRANSPARENTE.slice();
  pixel = desenharAnelRotacionado(pixel, x, y, 0.36, 0.17, -0.42, 0.004, 0.55);
  pixel = desenharAnelRotacionado(pixel, x, y, 0.36, 0.17, 0.42, 0.0035, 0.38);
  pixel = desenharPlaca(pixel, x, y, 0.285, 0.09);
  const pontos = [
    [0.305, 0.36],
    [0.405, 0.66],
    [0.5, 0.455],
    [0.595, 0.66],
    [0.695, 0.36],
  ];
  const corW = misturar(AMARELO, AMARELO_CLARO, 1 - y);
  // Em fundo transparente, misturar precisa partir do amarelo
  // com alfa proporcional a cobertura.
  let menor = Infinity;
  for (let i = 0; i < pontos.length - 1; i += 1) {
    menor = Math.min(
      menor,
      distanciaSegmento(
        x, y,
        pontos[i][0], pontos[i][1],
        pontos[i + 1][0], pontos[i + 1][1],
      ),
    );
  }
  const alfa = cobertura(menor, 0.042);
  if (alfa > 0) {
    pixel = [corW[0], corW[1], corW[2], Math.round(255 * alfa)];
  }
  return pixel;
}

const tabelaCrc = (() => {
  const tabela = new Int32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    tabela[n] = c;
  }
  return tabela;
})();

function crc32(buffer) {
  let crc = 0xffffffff;
  for (let i = 0; i < buffer.length; i += 1) {
    crc = tabelaCrc[(crc ^ buffer[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function blocoPng(tipo, dados) {
  const tamanho = Buffer.alloc(4);
  tamanho.writeUInt32BE(dados.length, 0);
  const corpo = Buffer.concat([Buffer.from(tipo, 'ascii'), dados]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(corpo), 0);
  return Buffer.concat([tamanho, corpo, crc]);
}

function gerarPng(tamanho, pixelEm) {
  const linhas = Buffer.alloc(tamanho * (1 + tamanho * 4));
  let posicao = 0;
  for (let linha = 0; linha < tamanho; linha += 1) {
    linhas[posicao] = 0; // filtro None
    posicao += 1;
    for (let coluna = 0; coluna < tamanho; coluna += 1) {
      const pixel = pixelEm(
        (coluna + 0.5) / tamanho,
        (linha + 0.5) / tamanho,
      );
      linhas[posicao] = pixel[0];
      linhas[posicao + 1] = pixel[1];
      linhas[posicao + 2] = pixel[2];
      linhas[posicao + 3] = pixel[3];
      posicao += 4;
    }
  }
  const cabecalho = Buffer.alloc(13);
  cabecalho.writeUInt32BE(tamanho, 0);
  cabecalho.writeUInt32BE(tamanho, 4);
  cabecalho[8] = 8; // bits por canal
  cabecalho[9] = 6; // RGBA
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    blocoPng('IHDR', cabecalho),
    blocoPng('IDAT', zlib.deflateSync(linhas, { level: 9 })),
    blocoPng('IEND', Buffer.alloc(0)),
  ]);
}

fs.mkdirSync(DESTINO, { recursive: true });
function pixelSplash(x, y) {
  // Splash nativa: so o W amarelo em fundo transparente sobre
  // o grafite do app.json. Sem aneis: com aneis, o Android
  // mostrava uma grade/elipses sem sentido antes da abertura.
  let pixel = TRANSPARENTE.slice();
  const pontos = [
    [0.24, 0.3],
    [0.37, 0.72],
    [0.5, 0.42],
    [0.63, 0.72],
    [0.76, 0.3],
  ];
  const corW = misturar(AMARELO, AMARELO_CLARO, 1 - y);
  let menor = Infinity;
  for (let i = 0; i < pontos.length - 1; i += 1) {
    menor = Math.min(
      menor,
      distanciaSegmento(
        x, y,
        pontos[i][0], pontos[i][1],
        pontos[i + 1][0], pontos[i + 1][1],
      ),
    );
  }
  const alfa = cobertura(menor, 0.045);
  if (alfa > 0) {
    pixel = [corW[0], corW[1], corW[2], Math.round(255 * alfa)];
  }
  return pixel;
}

const arquivos = [
  ['icon.png', TAMANHO, pixelIcone],
  ['adaptive-icon.png', TAMANHO, pixelAdaptativo],
  ['splash-icon.png', TAMANHO, pixelSplash],
  ['favicon.png', 196, pixelIcone],
];
for (const [nome, tamanho, pixelEm] of arquivos) {
  const caminho = path.join(DESTINO, nome);
  fs.writeFileSync(caminho, gerarPng(tamanho, pixelEm));
  console.log(`icone gerado: assets/${nome} (${tamanho}x${tamanho})`);
}
