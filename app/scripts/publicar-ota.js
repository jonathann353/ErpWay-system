// Publica a atualizacao dentro do app (OTA) a partir do
// `expo export`: monta o manifesto do protocolo expo-updates
// v1 (bundle + assets com hash) e copia os arquivos para a
// pasta que o workflow sobe na release fixa "app-ota".
// O servidor entrega o manifesto em /api/app/ota/manifest/ e
// o app baixa bundle/assets direto da release, conferindo o
// hash de cada arquivo. Sem conta Expo/EAS.
//
// Uso (workflow): node scripts/publicar-ota.js <dist> <saida>
// <plataforma> <base-url-da-release>
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const [dist, saida, plataforma, baseUrl] = process.argv.slice(2);
if (!dist || !saida || !plataforma || !baseUrl) {
  console.error('uso: publicar-ota.js <dist> <saida> <plataforma> <base-url>');
  process.exit(1);
}

const appJson = JSON.parse(fs.readFileSync(
  path.join(__dirname, '..', 'app.json'), 'utf8')).expo;
const atualizacao = JSON.parse(fs.readFileSync(
  path.join(__dirname, '..', 'atualizacao.json'), 'utf8'));
const metadata = JSON.parse(fs.readFileSync(
  path.join(dist, 'metadata.json'), 'utf8'));
const daPlataforma = metadata.fileMetadata?.[plataforma];
if (!daPlataforma?.bundle) {
  console.error(`export sem bundle para ${plataforma}`);
  process.exit(1);
}
if (atualizacao.versao !== appJson.version) {
  console.error(
    `atualizacao.json (${atualizacao.versao}) difere do ` +
    `app.json (${appJson.version}): suba os dois juntos.`);
  process.exit(1);
}

const TIPOS = {
  '.bundle': 'application/javascript',
  '.js': 'application/javascript',
  '.json': 'application/json',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.svg': 'image/svg+xml',
  '.ttf': 'font/ttf',
  '.otf': 'font/otf',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
};

fs.mkdirSync(saida, { recursive: true });

function publicarArquivo(relativo, extensaoForcada) {
  const dados = fs.readFileSync(path.join(dist, relativo));
  const hash = crypto.createHash('sha256').update(dados)
    .digest('base64url');
  const chave = crypto.createHash('md5').update(dados).digest('hex');
  const extensao = extensaoForcada
    || path.extname(relativo) || '.bin';
  const nome = `${chave}${extensao}`;
  fs.writeFileSync(path.join(saida, nome), dados);
  return {
    hash,
    key: chave,
    contentType: TIPOS[extensao] || 'application/octet-stream',
    fileExtension: extensao,
    url: `${baseUrl.replace(/\/$/, '')}/${nome}`,
  };
}

const launchAsset = publicarArquivo(daPlataforma.bundle, '.bundle');
const assets = (daPlataforma.assets || []).map((asset) =>
  publicarArquivo(asset.path, asset.ext ? `.${asset.ext}` : undefined));

// Id deterministico do conteudo: republicar o mesmo codigo
// nao vira "atualizacao nova" no aparelho de ninguem.
const semente = crypto.createHash('sha256')
  .update(`${appJson.runtimeVersion}:${plataforma}:`)
  .update(launchAsset.hash)
  .update(assets.map((a) => a.hash).join(','))
  .digest('hex');
const id = [
  semente.slice(0, 8), semente.slice(8, 12),
  `5${semente.slice(13, 16)}`,
  `${((parseInt(semente[16], 16) & 0x3) | 0x8).toString(16)}${semente.slice(17, 20)}`,
  semente.slice(20, 32),
].join('-');

const manifesto = {
  id,
  createdAt: process.env.OTA_CREATED_AT || new Date().toISOString(),
  runtimeVersion: appJson.runtimeVersion,
  launchAsset,
  assets,
  metadata: {},
  extra: {
    // Config publica do app: a versao exibida no rodape e a
    // comparacao de versao passam a ser as da atualizacao.
    expoClient: appJson,
    waygym: {
      versao: atualizacao.versao,
      notas: atualizacao.notas || [],
    },
  },
};

const destino = path.join(saida, `ota-manifest-${plataforma}.json`);
fs.writeFileSync(destino, JSON.stringify(manifesto, null, 2));
console.log(
  `OTA ${plataforma} v${atualizacao.versao} ` +
  `(runtime ${appJson.runtimeVersion}) manifesto ${id} ` +
  `com ${assets.length} asset(s) em ${destino}`);
