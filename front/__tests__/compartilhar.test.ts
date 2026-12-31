import { compartilhar, prontos } from '../src/compartilhar';

// O PDF que já está no aparelho vai direto para a folha de compartilhar; se ela falhar, o arquivo é baixado.
const URL_DO_PDF = '/api/method/rota.emissor.emissao.baixar?nota=N1&tipo=CT-e';
const g = globalThis as any;
const share = jest.fn(async () => undefined);
beforeEach(() => {
  prontos.clear();
  share.mockReset();
  g.File = class { constructor(public partes: unknown[], public name: string) {} };
  Object.defineProperty(g, 'navigator', { configurable: true, value: { canShare: () => true, share } });
  g.fetch = jest.fn(async () => ({ ok: true, blob: async () => 'da rede' }));
  g.caches = { match: jest.fn(async () => ({ blob: async () => 'do aparelho' })) };
});

const enviado = () => (share.mock.calls as any)[0][0].files[0].partes;

it('com o PDF pronto, o toque não espera a rede', async () => {
  prontos.add(URL_DO_PDF);
  expect(await compartilhar(URL_DO_PDF, 'DACTE.pdf', 'application/pdf')).toBe('compartilhado');
  expect(g.fetch).not.toHaveBeenCalled();
  expect(enviado()).toEqual(['do aparelho']);
});

it('sem a cópia conferida, busca no servidor', async () => {
  await compartilhar(URL_DO_PDF, 'DACTE.pdf', 'application/pdf');
  expect(g.caches.match).not.toHaveBeenCalled();
  expect(enviado()).toEqual(['da rede']);
});

it('a folha que o aparelho recusa vira download; fechar a folha não é erro', async () => {
  const link = { click: jest.fn() };
  g.document = { createElement: () => link };
  g.URL.createObjectURL = () => 'blob:x';
  g.URL.revokeObjectURL = () => undefined;
  share.mockRejectedValueOnce(Object.assign(new Error('não'), { name: 'NotAllowedError' }));
  expect(await compartilhar(URL_DO_PDF, 'DACTE.pdf', 'application/pdf')).toBe('baixado');
  expect(link.click).toHaveBeenCalledTimes(1);
  share.mockRejectedValueOnce(Object.assign(new Error('fechou'), { name: 'AbortError' }));
  expect(await compartilhar(URL_DO_PDF, 'DACTE.pdf', 'application/pdf')).toBe('compartilhado');
  expect(link.click).toHaveBeenCalledTimes(1);
  delete g.document;
});
