// O worker com o QueueClient de verdade do SDK (assinatura, caminhos, JSON) contra uma OCI Queue falsa local,
// que também faz o papel do Object Storage (URL pré-assinada) e do app (retorno). Nada sai para a rede.
// O formato segue os modelos do oci-queue (GetMessages, GetMessage) e a Queue API 20210201.
// A leitura em si (PP-OCRv6) é testada pelo app em rota/emissor/test_ocr.py; aqui ela é fixa.
import * as common from 'oci-common';
import { QueueClient } from 'oci-queue';
import assert from 'node:assert/strict';
import { generateKeyPairSync } from 'node:crypto';
import { createServer } from 'node:http';
import { after, before, beforeEach, test } from 'node:test';
import { rodar, TAMANHO_MAXIMO, TENTATIVAS } from './worker.mjs';

const FILA = 'ocid1.queue.oc1..falsa';
const PAGINAS = [{ largura: 100, altura: 100, linhas: [{ texto: 'DANFE', confianca: 1, caixa: [[0, 0], [9, 0], [9, 9], [0, 9]] }] }];
let servidor, base, estado;

before(async () => {
  servidor = createServer(async (req, res) => {
    const url = new URL(req.url, base);
    let corpo = '';
    for await (const parte of req) corpo += parte;
    const responder = (status, dados, tipo = 'application/json') => {
      res.writeHead(status, { 'Content-Type': tipo, 'opc-request-id': 'falso' });
      res.end(typeof dados === 'string' || Buffer.isBuffer(dados) ? dados : JSON.stringify(dados));
    };
    if (req.method === 'GET' && url.pathname === `/20210201/queues/${FILA}/messages`) {
      estado.assinaturas.push(req.headers.authorization || '');
      estado.pedidas.push(Object.fromEntries(url.searchParams));
      return responder(200, { messages: estado.fila.splice(0, 1) });
    }
    if (req.method === 'DELETE' && url.pathname.startsWith(`/20210201/queues/${FILA}/messages/`)) {
      estado.apagadas.push(decodeURIComponent(url.pathname.split('/').pop()));
      return responder(200, '');
    }
    if (req.method === 'GET' && url.pathname === '/p/par1/n/ns/b/ocr/o/ocr/a.jpg') {
      if (estado.fotoGrande) return responder(200, Buffer.alloc(TAMANHO_MAXIMO + 1), 'image/jpeg');
      return estado.fotoFalha ? responder(503, '') : responder(200, Buffer.from('foto'), 'image/jpeg');
    }
    if (req.method === 'POST' && url.pathname === '/api/method/rota.emissor.ocr.receber') {
      estado.retornos.push(JSON.parse(corpo));
      return responder(estado.statusDoApp, { message: {} });
    }
    responder(404, { code: 'NotFound' });
  });
  await new Promise((pronto) => servidor.listen(0, '127.0.0.1', pronto));
  base = `http://127.0.0.1:${servidor.address().port}`;
});

after(() => servidor.close());

beforeEach(() => {
  estado = { fila: [], apagadas: [], retornos: [], pedidas: [], assinaturas: [], statusDoApp: 200, fotoFalha: false, fotoGrande: false };
});

function fila() {
  const { privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
  const provedor = new common.SimpleAuthenticationDetailsProvider(
    'ocid1.tenancy.oc1..falsa', 'ocid1.user.oc1..falso', 'aa:'.repeat(15) + 'aa',
    privateKey.export({ type: 'pkcs8', format: 'pem' }), null, common.Region.SA_SAOPAULO_1,
  );
  const cliente = new QueueClient(
    { authenticationDetailsProvider: provedor },
    { retryConfiguration: { terminationStrategy: new common.MaxAttemptsTerminationStrategy(1) } },
  );
  cliente.endpoint = base;
  return cliente;
}

function mensagem(entrega = 1) {
  const conteudo = {
    foto: 'f1', objeto: 'ocr/a.jpg', tipo: 'image/jpeg',
    leitura: `${base}/p/par1/n/ns/b/ocr/o/ocr/a.jpg`,
    retorno: { url: `${base}/api/method/rota.emissor.ocr.receber`, token: 'tok' },
  };
  return {
    id: entrega, content: JSON.stringify(conteudo), receipt: `recibo-${entrega}`, deliveryCount: entrega,
    visibleAfter: new Date().toISOString(), expireAfter: new Date().toISOString(), createdAt: new Date().toISOString(),
  };
}

async function rodarUmaVez(ler = async () => PAGINAS) {
  let voltas = 0;
  const lidas = [];
  await rodar({ fila: fila(), queueId: FILA, ler: async (b) => (lidas.push(Buffer.from(b).toString()), ler(b)), parar: () => voltas++ > 0, espera: 0 });
  return lidas;
}

test('lê a foto pela URL da mensagem, devolve as linhas ao app e só então tira a mensagem da fila', async () => {
  estado.fila.push(mensagem());
  assert.deepEqual(await rodarUmaVez(), ['foto']);
  assert.deepEqual(estado.retornos, [{ foto: 'f1', token: 'tok', paginas: PAGINAS }]);
  assert.deepEqual(estado.apagadas, ['recibo-1']);
  assert.equal(estado.pedidas[0].visibilityInSeconds, '300');
  assert.match(estado.assinaturas[0], /^Signature /);
});

test('app fora do ar: a mensagem fica e volta para outro worker', async () => {
  estado.fila.push(mensagem());
  estado.statusDoApp = 502;
  await rodarUmaVez();
  assert.equal(estado.retornos.length, 1);
  assert.deepEqual(estado.apagadas, []);
});

test('token já usado (403): a mensagem sai sem repetir', async () => {
  estado.fila.push(mensagem());
  estado.statusDoApp = 403;
  await rodarUmaVez();
  assert.deepEqual(estado.apagadas, ['recibo-1']);
});

test('foto que não baixa fica na fila; na última tentativa o app recebe o erro', async () => {
  estado.fotoFalha = true;
  estado.fila.push(mensagem(1));
  await rodarUmaVez();
  assert.deepEqual([estado.retornos, estado.apagadas], [[], []]);

  estado.fila.push(mensagem(TENTATIVAS));
  await rodarUmaVez();
  assert.deepEqual(estado.retornos, [{ foto: 'f1', token: 'tok', erro: 'a foto respondeu HTTP 503' }]);
  assert.deepEqual(estado.apagadas, [`recibo-${TENTATIVAS}`]);
});

test('foto maior que 15 MB não chega ao OCR: o app recebe o erro na primeira entrega', async () => {
  estado.fotoGrande = true;
  estado.fila.push(mensagem(1));
  assert.deepEqual(await rodarUmaVez(), []);
  assert.deepEqual(estado.retornos, [{ foto: 'f1', token: 'tok', erro: 'foto maior que 15 MB' }]);
  assert.deepEqual(estado.apagadas, ['recibo-1']);
});
