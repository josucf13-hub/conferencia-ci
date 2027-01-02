import type { Nota } from '../../src/nota/comum';
import { celular, servidor, type Pedido } from './celular';

// A Nota autorizada e os PDF dela no app instalado (história 102 da spec #51): abrem sem sinal numa fiscalização.
const app = () => ({
  ...(require('../../src/guardadas') as typeof import('../../src/guardadas')),
  ...(require('../../src/compartilhar') as typeof import('../../src/compartilhar')),
  ...(require('../../src/rascunho-guardado') as typeof import('../../src/rascunho-guardado')),
  ...(require('../../src/nota/comum') as typeof import('../../src/nota/comum')),
});
const doc = (tipo: string, situacao: string, chave: string) => ({ tipo, situacao, chave, qrcode: `https://qr.exemplo/${chave}`, numero: 1, autorizado_em: '2026-12-26 10:00:00' });
const nota = (name = 'NOTA-1', mais: object = {}) => ({
  name, creation: '2026-12-26 10:00:00', situacao: 'Autorizada', valor_frete: 1500, placa: 'DEM1A01', origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia',
  participantes: [{ papel: 'Remetente', nome: 'REMETENTE FICTICIO' }], pendencias: [], nfes: [], eventos: [], reboques: [], avisos: [],
  documentos: [doc('CT-e', 'Autorizado', 'C1'), doc('MDF-e', 'Autorizado', 'M1')], ...mais,
}) as unknown as Nota;
const bytes = (texto: string) => new Uint8Array(Buffer.from(texto));
const semRede = () => servidor(() => new Error('fetch failed'));

// O servidor com estas Notas: ler devolve a Nota, e baixar, um PDF com o endereço dentro.
let notas: Nota[];
const responder = ({ url }: Pedido) => {
  const { searchParams: q } = new URL(url, 'http://servidor.exemplo');
  if (url.includes('emissao.ler')) return { json: { message: notas.find((n) => n.name === q.get('nota')) } };
  if (url.includes('.baixar')) return { bytes: bytes(`%PDF ${q}`) };
  if (url.includes('notas.listar')) return { json: { message: { notas, quantas: notas.length, achadas: notas.length, por_situacao: {} } } };
  if (url.includes('app_nativo.inicio')) return { json: { message: { marca: null, frete: false } } };
  return { json: { message: [] } };
};
const noAparelho = () => [...celular.arquivos.keys()];
const aberto = () => Buffer.from(celular.arquivos.get(celular.visualizar.mock.lastCall![0])!).toString();

beforeEach(() => {
  jest.resetModules(); // cada teste abre o app de novo
  celular.cofre.set('sessao', JSON.stringify({ acesso: 'a', renovacao: 'r', vence: Date.now() + 3_600_000 }));
  notas = [nota()];
  app(); // o Expo instala o fetch dele ao carregar
});

it('guarda a Nota e os PDF cifrados e, sem sinal, abre os dois depois de fechar o app', async () => {
  servidor(responder);
  await app().guardarNota(nota());
  const guardado = [...celular.arquivos.values()].map((b) => Buffer.from(b).toString('latin1')).join();
  expect(guardado).not.toMatch(/REMETENTE|%PDF/);

  jest.resetModules();
  app();
  semRede();
  expect(await app().guardadas()).toMatchObject([{ name: 'NOTA-1', situacao: 'Autorizada', placa: 'DEM1A01', remetente: 'REMETENTE FICTICIO', valor_frete: 1500 }]);
  expect((await app().abrirNota('NOTA-1')).documentos[1].qrcode).toBe('https://qr.exemplo/M1');
  await app().verPdf(app().urlDe('NOTA-1', 'MDF-e'), 'DAMDFE-NOTA-1.pdf', 'application/pdf');
  expect(aberto()).toBe('%PDF nota=NOTA-1&tipo=MDF-e');
  expect(celular.visualizar.mock.lastCall![0]).toMatch(/^file:\/\/\/cache\/.*DAMDFE-NOTA-1\.pdf$/); // a cópia aberta fica no cache
});

it('com dois MDF-e, cada um abre o seu PDF', async () => {
  servidor(responder);
  await app().guardarNota(nota('NOTA-1', { documentos: [doc('MDF-e', 'Autorizado', 'M1'), doc('MDF-e', 'Autorizado', 'M2')] }));
  semRede();
  await app().verPdf(app().urlDe('NOTA-1', 'MDF-e', undefined, 'M1'), 'DAMDFE-NOTA-1.pdf', 'application/pdf');
  expect(aberto()).toContain('chave=M1');
});

it('a que não tem documento autorizado não fica, e a sem mudança não baixa os PDF de novo', async () => {
  const pedidos = servidor(responder);
  await app().guardarNota(nota('RASCUNHO', { situacao: 'Rascunho', documentos: [] }));
  expect(noAparelho()).toEqual([]);

  await app().guardarAutorizadas([nota()] as never);
  await app().guardarAutorizadas([nota()] as never);
  expect(pedidos.filter((p) => p.url.includes('.baixar'))).toHaveLength(2);
});

it('encerrada muda na lista; cancelada sai dela; a NFS-e cancelada troca o PDF pelo que tem a marca', async () => {
  servidor(responder);
  const nfse = (situacao: string, da: string) => nota('NOTA-2', { situacao: da, eventos: da === 'Cancelada' ? [{}] : [], documentos: [doc('NFS-e', situacao, 'N1')] });
  await app().guardarNota(nota());
  await app().guardarNota(nfse('Autorizado', 'Autorizada'));

  await app().guardarNota(nota('NOTA-1', { situacao: 'Encerrada', documentos: [doc('CT-e', 'Autorizado', 'C1'), doc('MDF-e', 'Encerrado', 'M1')] }));
  servidor((p) => (p.url.includes('.baixar') ? { bytes: bytes('%PDF CANCELADA') } : responder(p)));
  await app().guardarNota(nfse('Cancelado', 'Cancelada'));

  semRede();
  expect((await app().guardadas()).map((n) => [n.name, n.situacao])).toEqual([['NOTA-1', 'Encerrada']]);
  await app().verPdf(app().urlDe('NOTA-2', 'NFS-e'), 'x.pdf', 'application/pdf');
  expect(aberto()).toBe('%PDF CANCELADA');
  await expect(app().verPdf(app().urlDe('NOTA-1', 'MDF-e'), 'x.pdf', 'application/pdf')).rejects.toBeInstanceOf(TypeError); // o do encerrado sai
});

it('ficam 30: a mais antiga sai, e a mais antiga que todas nem entra', async () => {
  const pedidos = servidor(responder);
  const dia = (n: number) => nota(`NOTA-${n}`, { creation: `2026-11-${String(n).padStart(2, '0')} 08:00:00` });
  for (let n = 1; n <= 30; n++) await app().guardarNota(dia(n));
  await app().guardarNota(nota('NOVA'));
  let nomes = (await app().guardadas()).map((n) => n.name);
  expect(nomes).toHaveLength(30);
  expect(nomes[0]).toBe('NOVA');
  expect(nomes).not.toContain('NOTA-1');
  expect(noAparelho().join()).not.toContain('/NOTA-1/');

  const antes = pedidos.length;
  await app().guardarNota(dia(1));
  nomes = (await app().guardadas()).map((n) => n.name);
  expect(nomes).toHaveLength(30);
  expect(nomes).not.toContain('NOTA-1');
  expect(pedidos).toHaveLength(antes); // nem gasta internet com os PDF dela
});

it('sair da conta apaga tudo, também a cópia aberta', async () => {
  servidor(responder);
  await app().guardarNota(nota());
  await app().verPdf(app().urlDe('NOTA-1', 'MDF-e'), 'x.pdf', 'application/pdf');
  await app().apagarTudo();
  expect(noAparelho()).toEqual([]);
  semRede();
  expect(await app().guardadas()).toEqual([]);
  await expect(app().abrirNota('NOTA-1')).rejects.toBeInstanceOf(TypeError);
});

it('a sessão que acabou (aparelho removido, conta excluída em outro lugar) apaga na primeira resposta', async () => {
  servidor(responder);
  await app().guardarNota(nota());
  servidor(({ url }) => (url.includes('get_token') ? { status: 401 } : { status: 401, json: {} }));
  await expect(app().abrirNota('NOTA-1')).rejects.toThrow('Sua sessão terminou.');
  expect(noAparelho()).toEqual([]);
});

it('outra pessoa que entra no mesmo aparelho não vê as Notas da anterior', async () => {
  servidor(responder);
  await app().guardarNota(nota());
  celular.cofre.set('login', JSON.stringify({ verificador: 'v', state: 's' }));
  servidor(({ url }) => ({ json: url.endsWith('get_token') ? { access_token: 'b', refresh_token: 'rb', expires_in: 3600 } : { message: { usuario: 'outra' } } }));
  await (require('../../src/servidor') as { concluirLogin: (c: string, s: string) => Promise<void> }).concluirLogin('codigo', 's');
  expect(noAparelho()).toEqual([]);
});

it('o PDF que chega depois do Sair não volta para o aparelho', async () => {
  let responderDepois = () => {};
  servidor(responder);
  const rede = globalThis.fetch;
  globalThis.fetch = (async (url: string, init: RequestInit) => {
    if (url.includes('.baixar')) await new Promise<void>((ok) => (responderDepois = ok));
    return rede(url, init);
  }) as typeof fetch;
  const guardando = app().guardarNota(nota()).catch(() => undefined);
  while (!noAparelho().length) await new Promise((ok) => setTimeout(ok, 5));
  await new Promise((ok) => setTimeout(ok, 20));
  await app().apagarTudo();
  responderDepois();
  await guardando;
  expect(noAparelho()).toEqual([]);
});

it('arquivo quebrado não esconde os outros nem derruba, e a cópia se refaz com internet', async () => {
  servidor(responder);
  await app().guardarNota(nota());
  await app().guardarNota(nota('NOTA-2'));
  for (const uri of noAparelho()) if (uri.includes('/NOTA-1/')) celular.arquivos.set(uri, new Uint8Array(40));

  semRede();
  expect((await app().guardadas()).map((n) => n.name)).toEqual(['NOTA-2']);
  await expect(app().abrirNota('NOTA-1')).rejects.toThrow('Sem conexão');
  await expect(app().verPdf(app().urlDe('NOTA-1', 'CT-e'), 'x.pdf', 'application/pdf')).rejects.toThrow('Sem conexão');

  servidor(responder);
  expect((await app().abrirNota('NOTA-1')).name).toBe('NOTA-1');
  await app().guardarAutorizadas([nota()] as never);
  semRede();
  expect(await app().guardadas()).toHaveLength(2);
  await app().verPdf(app().urlDe('NOTA-1', 'CT-e'), 'x.pdf', 'application/pdf');
  expect(aberto()).toContain('tipo=CT-e');
});

it('um PDF quebrado sozinho se refaz na próxima vez que a lista abre', async () => {
  servidor(responder);
  await app().guardarNota(nota());
  const pdf = noAparelho().find((uri) => uri.includes('CT-e'))!;
  celular.arquivos.set(pdf, new Uint8Array(40));
  semRede();
  await expect(app().verPdf(app().urlDe('NOTA-1', 'CT-e'), 'x.pdf', 'application/pdf')).rejects.toThrow('Sem conexão');
  servidor(responder);
  await app().guardarAutorizadas([nota()] as never);
  semRede();
  await app().verPdf(app().urlDe('NOTA-1', 'CT-e'), 'x.pdf', 'application/pdf');
  expect(aberto()).toContain('tipo=CT-e');
});

it('sem espaço para a cópia, o PDF abre com internet e nada fica pela metade', async () => {
  servidor(responder);
  celular.cheio = (uri) => !uri.includes('x.pdf');
  await expect(app().guardarNota(nota())).rejects.toThrow('No space');
  await app().verPdf(app().urlDe('NOTA-1', 'CT-e'), 'x.pdf', 'application/pdf');
  expect(aberto()).toContain('tipo=CT-e');
  expect(noAparelho().filter((uri) => !uri.endsWith('x.pdf'))).toEqual([]);
});

it('com o servidor fora do ar, a cópia vale como sem sinal; na recusa, não', async () => {
  servidor(responder);
  await app().guardarNota(nota());
  servidor(() => ({ status: 503 }));
  expect((await app().abrirNota('NOTA-1')).name).toBe('NOTA-1');
  await app().verPdf(app().urlDe('NOTA-1', 'CT-e'), 'x.pdf', 'application/pdf');
  expect(celular.visualizar).toHaveBeenCalledTimes(1);
  servidor(() => ({ status: 403, json: { _server_messages: JSON.stringify([JSON.stringify({ message: 'Essa Nota não é sua.' })]) } }));
  await expect(app().abrirNota('NOTA-1')).rejects.toThrow('Essa Nota não é sua.');
});

it('sem app de PDF no aparelho, o PDF vai para a folha de compartilhar', async () => {
  servidor(responder);
  celular.visualizar.mockRejectedValue(new Error('No app'));
  await app().verPdf(app().urlDe('NOTA-1', 'CT-e'), 'x.pdf', 'application/pdf');
  expect(celular.compartilhar).toHaveBeenCalledWith(expect.stringContaining('x.pdf'), expect.objectContaining({ mimeType: 'application/pdf' }));
});

it('Sair no meio de uma gravação também não deixa nada', async () => {
  servidor(responder);
  const { guardarNota, apagarTudo } = app();
  let saindo: Promise<void> | undefined;
  celular.cheio = () => ((saindo ??= apagarTudo()), false);
  await guardarNota(nota());
  await saindo;
  expect(noAparelho()).toEqual([]);
});

it('a leitura velha, ainda baixando os PDF, não termina por cima da Nota cancelada depois', async () => {
  servidor(responder);
  const { guardarNota, guardadas } = app();
  await Promise.all([guardarNota(nota()), guardarNota(nota('NOTA-1', { situacao: 'Cancelada', eventos: [{}], documentos: [doc('CT-e', 'Cancelado', 'C1')] }))]);
  expect(await guardadas()).toEqual([]);
});

// O motorista da frota (rota/emissor/viagens.py) passa na fiscalização sem sinal, com o app reaberto.
it('sem sinal, quem só dirige abre a lista, a viagem e os PDF; fora da frota, não fica nada', async () => {
  const viagem = { name: 'NOTA-9', mdfe_aberto: true, documentos: [doc('CT-e', 'Autorizado', 'C9'), doc('MDF-e', 'Cancelado', 'M9')] };
  servidor((p) => (p.url.includes('viagens.listar') ? { json: { message: [viagem] } } : p.url.includes('viagens.ler') ? { json: { message: viagem } } : responder(p)));
  await app().guardarNota(nota()); // a mesma pessoa também emite
  app().marcarSoDirige(true);
  await app().lerViagem();
  await app().lerViagem('NOTA-9');
  const pdfs = app().pdfsDaViagem('NOTA-9', viagem.documentos);
  expect(pdfs).toHaveLength(1); // o documento cancelado não vale na estrada
  await app().guardarViagem(pdfs);
  expect([...celular.arquivos.values()].map((b) => Buffer.from(b).toString('latin1')).join()).not.toMatch(/NOTA-9|%PDF/);

  jest.resetModules();
  app();
  semRede();
  expect(app().soDirigia()).toBe(true);
  expect(await app().lerViagem()).toEqual([viagem]);
  expect(await app().lerViagem('NOTA-9')).toEqual(viagem);
  await app().verPdf(pdfs[0], 'DACTE-NOTA-9.pdf', 'application/pdf');
  expect(aberto()).toContain('chave=C9');
  expect(await app().guardadas()).toHaveLength(1); // as viagens não entram na lista de Notas

  app().marcarSoDirige(false);
  await app().esquecerViagens([]);
  await expect(app().lerViagem()).rejects.toThrow();
  await expect(app().lerViagem('NOTA-9')).rejects.toThrow();
  expect(noAparelho().filter((f) => f.includes('viagem-'))).toEqual([]);
  expect(await app().guardadas()).toHaveLength(1);
});
