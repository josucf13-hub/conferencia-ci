// O que abre sem internet no Nota Fácil Caminhoneiro (#67, #86, história 102 da spec #51), sempre com a rede primeiro:
// - rota-pdf-v1: o DACTE, o DAMDFE, o MDF-e da transportadora e a leitura da Nota que já tem documento autorizado (o QR
//   sai dela), e as viagens do motorista da frota. O rascunho não entra: a cópia velha poderia ser editada e subir por cima da nova. O XML passa direto.
//   Quem pede e guarda os arquivos sozinho, ao autorizar, é src/guardadas.ts; quem apaga, no Sair e ao excluir a conta, é
//   apagarTudo (src/rascunho-guardado.ts), que repete o nome deste cache.
// - rota-app-v1: a página e os arquivos do app, para ele abrir depois de fechado. Sem dado de ninguém.
const CACHE = 'rota-pdf-v1';
const APP = 'rota-app-v1';
const PAGINA = '/emissor/inicio';
const PDF = /\/api\/method\/rota\.emissor\.((emissao\.baixar|subcontratacao\.baixar_mdfe|viagens\.baixar)\?|viagens\.listar$)/;
const LER = /\/api\/method\/rota\.emissor\.(emissao|viagens)\.ler\?/;
const FIXO = /\/emissor\/_expo\/static\//; // o nome muda com o conteúdo
const ARQUIVO = /\/emissor\/(assets|fontes|icon\.png|fechou-nota\.svg|favicon\.ico|manifest\.json)/;

// Depois do Sair, uma resposta que ainda estava a caminho não volta para o aparelho.
let geracao = 0;

// Guarda a página nova só depois de todos os arquivos dela: a cópia nunca mistura duas versões, e a velha sai no fim.
async function guardarApp(pagina) {
  const html = await pagina.clone().text();
  const cache = await caches.open(APP);
  const nomes = (texto) => texto.match(/\/emissor\/(?:_expo\/static|fontes|assets)\/[^"'\s)]+\.\w+/g) ?? [];
  const quer = new Set(nomes(html));
  for (const nome of quer) {
    let arquivo = await cache.match(nome);
    if (!arquivo) {
      arquivo = await fetch(nome);
      if (!arquivo.ok) return;
      await cache.put(nome, arquivo.clone());
    }
    // As telas vêm em arquivos separados, com o endereço dentro do principal.
    if (nome.endsWith('.js')) for (const outro of nomes(await arquivo.text())) if (FIXO.test(outro)) quer.add(outro);
  }
  await cache.put(PAGINA, pagina);
  for (const pedido of await cache.keys()) {
    const { pathname } = new URL(pedido.url);
    if (FIXO.test(pathname) && !quer.has(pathname)) await cache.delete(pedido);
  }
}

const html = (r) => r.ok && !r.redirected && (r.headers.get('content-type') ?? '').includes('text/html');

self.addEventListener('install', (evento) => {
  self.skipWaiting();
  evento.waitUntil(fetch(PAGINA).then((r) => html(r) && guardarApp(r)).catch(() => {}));
});
self.addEventListener('activate', (evento) => evento.waitUntil(self.clients.claim()));
self.addEventListener('message', (evento) => {
  if (evento.data !== 'apagar') return;
  geracao++;
  evento.waitUntil(caches.delete(CACHE));
});

// O que a Nota lida deixa no aparelho: a cópia, ou nada se ela não tem documento autorizado.
async function guardarNota(pedido, resposta, minha) {
  const nota = LER.test(pedido.url) ? (await resposta.clone().json()).message : null;
  const cache = await caches.open(CACHE);
  if (minha !== geracao) return;
  if (nota && !nota.documentos?.some((d) => d.situacao === 'Autorizado' || d.situacao === 'Encerrado')) return cache.delete(pedido);
  return cache.put(pedido, resposta);
}

self.addEventListener('fetch', (evento) => {
  const pedido = evento.request;
  if (pedido.method !== 'GET') return;
  if (pedido.mode === 'navigate') {
    if (!/\/emissor(\/|$)/.test(new URL(pedido.url).pathname)) return;
    evento.respondWith(
      fetch(pedido)
        .then((r) => {
          if (html(r)) evento.waitUntil(guardarApp(r.clone()).catch(() => {}));
          return r;
        })
        .catch(() => caches.match(PAGINA).then((guardada) => guardada ?? Response.error())),
    );
  } else if (FIXO.test(pedido.url)) {
    evento.respondWith(caches.match(pedido.url).then((guardado) => guardado ?? fetch(pedido)));
  } else if (ARQUIVO.test(pedido.url)) {
    evento.respondWith(
      fetch(pedido)
        .then((r) => {
          if (r.ok) {
            const copia = r.clone();
            evento.waitUntil(caches.open(APP).then((cache) => cache.put(pedido.url, copia)));
          }
          return r;
        })
        .catch(() => caches.match(pedido.url).then((guardado) => guardado ?? Response.error())),
    );
  } else if (LER.test(pedido.url) || (PDF.test(pedido.url) && !pedido.url.includes('formato=xml'))) {
    const minha = geracao;
    evento.respondWith(
      fetch(pedido)
        .then(async (r) => {
          if (r.ok) evento.waitUntil(guardarNota(pedido, r.clone(), minha).catch(() => {}));
          // Servidor fora do ar: a cópia vale como sem sinal.
          return r.status >= 500 ? ((await caches.match(pedido)) ?? r) : r;
        })
        .catch(() => caches.match(pedido).then((guardada) => guardada ?? Response.error())),
    );
  }
});
