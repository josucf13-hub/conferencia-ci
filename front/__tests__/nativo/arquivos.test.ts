import { celular, servidor } from './celular';

// Arquivos no app instalado (#99): PDF da Nota pela folha de compartilhar, com cópia para abrir sem sinal (#67).
const { compartilhar, abrir } = { compartilhar: (...a: [string, string, string]) => modulo().compartilhar(...a), abrir: (...a: [string, string, string]) => modulo().abrir(...a) };
let carregado: typeof import('../../src/compartilhar') | undefined;
const modulo = () => (carregado ??= require('../../src/compartilhar') as typeof import('../../src/compartilhar'));
const PDF = new Uint8Array([37, 80, 68, 70]);

beforeEach(() => {
  jest.resetModules();
  carregado = undefined;
  modulo();
});

it('baixa com o token e compartilha; sem sinal abre a cópia guardada', async () => {
  celular.cofre.set('sessao', JSON.stringify({ acesso: 'acesso-1', renovacao: 'r', vence: Date.now() + 3_600_000 }));
  celular.arquivos.set('file:///documentos/notas/N/nota', new Uint8Array()); // a Nota já está guardada (guardadas.native.ts)
  const pedidos = servidor(() => ({ bytes: PDF }));
  await compartilhar('/api/method/rota.emissor.emissao.baixar?nota=N', 'DACTE-N.pdf', 'application/pdf');
  expect(pedidos[0].cabecalhos).toMatchObject({ Authorization: 'Bearer acesso-1' });
  expect(celular.arquivos.get('file:///cache/abertos/DACTE-N.pdf')).toEqual(PDF);
  const guardado = [...celular.arquivos].find(([uri]) => uri.includes('/notas/N/baixar'))!;
  expect(Buffer.from(guardado[1]).toString('latin1')).not.toContain('%PDF'); // cifrado
  celular.arquivos.delete('file:///cache/abertos/DACTE-N.pdf');

  servidor(() => new Error('fetch failed'));
  await compartilhar('/api/method/rota.emissor.emissao.baixar?nota=N', 'DACTE-N.pdf', 'application/pdf');
  expect(celular.arquivos.get('file:///cache/abertos/DACTE-N.pdf')).toEqual(PDF);
  expect(celular.compartilhar).toHaveBeenCalledTimes(2);
  expect(celular.compartilhar).toHaveBeenLastCalledWith('file:///cache/abertos/DACTE-N.pdf', expect.objectContaining({ mimeType: 'application/pdf' }));
});

it('sem sinal e sem cópia, e na recusa do servidor, a tela mostra o motivo', async () => {
  servidor(() => new Error('fetch failed'));
  await expect(compartilhar('/x?nota=N', 'DACTE-N.pdf', 'application/pdf')).rejects.toBeInstanceOf(TypeError);
  servidor(() => ({ status: 403, json: { _server_messages: JSON.stringify([JSON.stringify({ message: 'Essa Nota não é sua.' })]) } }));
  await expect(abrir('/x', 'CTe-N.xml', 'application/xml')).rejects.toThrow('Essa Nota não é sua.');
  expect(celular.compartilhar).not.toHaveBeenCalled();
});

it('o PDF do contador convidado não fica guardado: sem sinal, não abre a cópia (#125)', async () => {
  servidor(() => ({ bytes: PDF }));
  const contador = () => modulo().compartilhar('/api/method/rota.emissor.contador.baixar?chave=N', 'DACTE-N.pdf', 'application/pdf', false, false);
  await contador();
  expect([...celular.arquivos.keys()][0]).not.toContain('/documentos/');
  servidor(() => new Error('fetch failed'));
  await expect(contador()).rejects.toBeInstanceOf(TypeError);
});
