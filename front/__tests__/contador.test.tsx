import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

let mockLargura = 390;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({ __esModule: true, default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }) }));

// Contador convidado (#125): a tela do contador e a do Emitente. Formato da API em rota/emissor/test_contador.py.
const CHAVE = '5226'.padEnd(44, '1');
const alfa = { name: 'a1', emitente: 'e1', razao_social: 'ALFA TRANSPORTES', documento: '11222333000181', chaves: [] as object[] };
const beta = { name: 'a2', emitente: 'e2', razao_social: 'BETA TRANSPORTES', documento: '44555666000105', chaves: [] };
const cte = { tipo: 'CT-e', numero: 7, serie: 1, chave: CHAVE, situacao: 'Autorizado', autorizado_em: '2026-12-20 10:00:00', origem_municipio: 'Goiânia', origem_uf: 'GO', destino_municipio: 'Uberlândia', destino_uf: 'MG' };
const erro = (mensagem: string) => ({ falha: { _server_messages: JSON.stringify([JSON.stringify({ message: mensagem })]) } });

let chamadas: { url: string; corpo?: unknown }[] = [];
let respostas: Record<string, unknown> = {};

beforeEach(() => {
  chamadas = [];
  respostas = {};
  mockLargura = 390;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const dada = respostas[url.split('?')[0].split('.').pop() as string];
    const resposta = typeof dada === 'function' ? await dada() : dada;
    const falha = (resposta as { falha?: object } | undefined)?.falha;
    return { ok: !falha, status: falha ? 403 : 200, json: async () => falha ?? { message: resposta }, blob: async () => new Blob(['arquivo']) };
  }) as unknown as typeof fetch;
  Object.assign(globalThis.navigator, { canShare: () => true, share: jest.fn(async () => {}) });
});

const abrir = async (rota: string) => {
  await renderRouter('./src/app', { initialUrl: rota });
};
const tocar = async (nome: string) => fireEvent.press(await screen.findByRole('button', { name: nome }));

it('aceita o convite e baixa XML, PDF, ZIP e planilha do Emitente escolhido', async () => {
  respostas = { meus: { convites: [beta], emitentes: [alfa] }, aceitar: { convites: [], emitentes: [alfa, beta] }, documentos: [cte] };
  await abrir('/contador');
  await tocar('Aceitar o convite de BETA TRANSPORTES');
  await fireEvent.press(await screen.findByRole('radio', { name: /^BETA TRANSPORTES \(44.555.666\/0001-05\)/ }));
  await fireEvent.changeText(screen.getByLabelText('Mês (MM/AAAA)'), '12/2026');
  await tocar('Ver os documentos do mês');
  expect(await screen.findByText('CT-e 7, série 1: Autorizado. Goiânia/GO a Uberlândia/MG.')).toBeTruthy();
  await tocar(`Baixar XML: CT-e 7`);
  await tocar(`Baixar PDF: CT-e 7`);
  await tocar('Baixar o ZIP dos XML');
  await tocar('Baixar a planilha do mês');
  await waitFor(() => expect(chamadas).toHaveLength(7));
  const pedido = (i: number) => chamadas[i].url.replace('/api/method/', '');
  expect(chamadas[1]).toEqual({ url: '/api/method/rota.nucleo.contador.aceitar', corpo: { acesso: 'a2' } });
  expect(pedido(2)).toBe('rota.emissor.contador.documentos?emitente=e2&mes=2026-12');
  expect(pedido(3)).toBe(`rota.emissor.contador.baixar?emitente=e2&chave=${CHAVE}&formato=xml`);
  expect(pedido(4)).toBe(`rota.emissor.contador.baixar?emitente=e2&chave=${CHAVE}&formato=pdf`);
  expect(pedido(5)).toBe('rota.emissor.contador.zip_do_mes?emitente=e2&mes=2026-12');
  expect(pedido(6)).toBe('rota.emissor.contador.relacao_do_mes?emitente=e2&mes=2026-12');
});

it('o acesso retirado some da tela com o motivo', async () => {
  respostas = { meus: { convites: [], emitentes: [alfa] }, documentos: [cte] };
  await abrir('/contador');
  await tocar('Ver os documentos do mês');
  await screen.findByRole('button', { name: 'Baixar XML: CT-e 7' });
  respostas = { meus: { convites: [], emitentes: [] }, documentos: erro('Você não tem acesso aos documentos deste Emitente.') };
  await tocar('Ver os documentos do mês');
  expect(await screen.findByText('Você não tem acesso aos documentos deste Emitente.')).toBeTruthy();
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Baixar XML: CT-e 7' })).toBeNull());
  expect(screen.queryByText(/ALFA TRANSPORTES/)).toBeNull();
});

it('a chave de API aparece uma vez e pode ser revogada', async () => {
  const comChave = { convites: [], emitentes: [{ ...alfa, chaves: [{ name: 'c1', final: 'wxyz', vence_em: '2027-06-30' }] }] };
  respostas = { meus: { convites: [], emitentes: [alfa] }, criar_chave: { name: 'c1', chave: 'btc_valor-wxyz', ...comChave }, revogar_chave: { convites: [], emitentes: [alfa] } };
  await abrir('/contador');
  await fireEvent.changeText(await screen.findByLabelText('Vale até (DD/MM/AAAA)'), '30/06/2027');
  await tocar('Criar chave de API');
  expect(await screen.findByText('btc_valor-wxyz')).toBeTruthy();
  expect(chamadas[1].corpo).toEqual({ acesso: 'a1', vence_em: '2027-06-30' });
  await tocar('Já guardei a chave');
  expect(screen.queryByText('btc_valor-wxyz')).toBeNull();
  expect(screen.getByText('Chave terminada em wxyz, vale até 30/06/2027.')).toBeTruthy();
  await tocar('Revogar a chave terminada em wxyz');
  await waitFor(() => expect(screen.queryByText(/terminada em wxyz/)).toBeNull());
  expect(chamadas[2].corpo).toEqual({ chave: 'c1' });
});

it('o Emitente convida, vê quem tem acesso e retira com confirmação', async () => {
  const ana = { name: 'a1', emitente: 'e1', cpf: '23108587811', email: 'ana@exemplo.com', situacao: 'Convidado', aceito_em: null, razao_social: 'ALFA TRANSPORTES' };
  respostas = { contadores: [], convidar: [ana], retirar: [] };
  await abrir('/contadores');
  expect(await screen.findByText('Nenhum contador tem acesso.')).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('CPF do contador'), '231.085.878-11');
  await fireEvent.changeText(screen.getByLabelText('E-mail do contador'), 'ana@exemplo.com');
  await tocar('Convidar o contador');
  expect(await screen.findByText('ana@exemplo.com, CPF 231.085.878-11. Ainda não aceitou o convite.')).toBeTruthy();
  expect(chamadas[1].corpo).toEqual({ cpf: '23108587811', email: 'ana@exemplo.com' });
  await tocar('Retirar o acesso de ana@exemplo.com');
  expect(chamadas).toHaveLength(2);
  await tocar('Sim, retirar o acesso de ana@exemplo.com');
  await act(async () => {});
  expect(chamadas[2].corpo).toEqual({ acesso: 'a1' });
  expect(await screen.findByText('Nenhum contador tem acesso.')).toBeTruthy();
});

it('no computador, clientes e documentos vêm em tabela', async () => {
  mockLargura = 1280;
  respostas = { meus: { convites: [], emitentes: [{ ...alfa, chaves: [{ name: 'c1', final: 'wxyz', vence_em: '2027-06-30' }] }, beta] }, documentos: [cte, { ...cte, tipo: 'MDF-e', numero: 9, situacao: 'Cancelado', chave: CHAVE.replace('5226', '5227') }] };
  await abrir('/contador');
  for (const coluna of ['Cliente', 'CNPJ ou CPF', 'Chaves de API']) expect(await screen.findByText(coluna)).toBeTruthy();
  expect(screen.getByText('11.222.333/0001-81')).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: /^BETA TRANSPORTES \(44.555.666\/0001-05\)/ }));
  await fireEvent.press(screen.getByRole('radio', { name: /^ALFA TRANSPORTES \(11.222.333\/0001-81\)/ }));
  await tocar('Ver os documentos do mês');
  for (const coluna of ['Documento', 'Trajeto', 'Autorizado em', 'Situação']) expect(await screen.findByText(coluna)).toBeTruthy();
  expect(screen.getAllByText('20/12/2026')).toHaveLength(2);
  expect(screen.getByRole('button', { name: 'Baixar PDF: CT-e 7' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Baixar PDF: MDF-e 9' })).toBeNull(); // cancelado não tem PDF
});

it('sem sinal ao baixar, a lista do mês continua na tela', async () => {
  respostas = { meus: { convites: [], emitentes: [alfa] }, documentos: [cte] };
  await abrir('/contador');
  await tocar('Ver os documentos do mês');
  await screen.findByRole('button', { name: 'Baixar XML: CT-e 7' });
  const caiu = () => Promise.reject(new TypeError('Failed to fetch'));
  respostas = { meus: caiu, baixar: caiu };
  await tocar('Baixar XML: CT-e 7');
  expect(await screen.findByText('Sem conexão. Confira a internet e tente de novo.')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Baixar XML: CT-e 7' })).toBeTruthy();
});

it('ao voltar para a tela, o convite novo aparece, e a lista e o que foi digitado ficam', async () => {
  respostas = { meus: { convites: [], emitentes: [alfa] }, documentos: [cte], contadores: [] };
  await abrir('/contador');
  await tocar('Ver os documentos do mês');
  await screen.findByRole('button', { name: 'Baixar XML: CT-e 7' });
  await fireEvent.changeText(screen.getByLabelText('Vale até (DD/MM/AAAA)'), '30/06');
  await act(async () => router.push('/contadores'));
  respostas.meus = { convites: [beta], emitentes: [alfa] };
  await act(async () => router.back());
  expect(await screen.findByRole('button', { name: 'Aceitar o convite de BETA TRANSPORTES' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Baixar XML: CT-e 7' })).toBeTruthy();
  expect(screen.getByLabelText('Vale até (DD/MM/AAAA)').props.value).toBe('30/06');
  expect(chamadas.filter((c) => c.url.includes('.documentos'))).toHaveLength(1); // cada leitura entra na trilha: só no toque
});

it('sem resposta, a tela do contador oferece tentar de novo', async () => {
  respostas = { meus: erro('O servidor não respondeu.') };
  await abrir('/contador');
  expect(await screen.findByText('O servidor não respondeu.')).toBeTruthy();
  respostas.meus = { convites: [], emitentes: [] };
  await tocar('Tentar de novo');
  expect(await screen.findByText('Nenhum cliente convidou você ainda')).toBeTruthy();
});

it('sem resposta, a tela de quem convida também oferece; e a leitura da volta não apaga o que foi digitado', async () => {
  respostas = { contadores: erro('O servidor não respondeu.'), meus: { convites: [], emitentes: [] } };
  await abrir('/contadores');
  expect(await screen.findByText('O servidor não respondeu.')).toBeTruthy();
  respostas.contadores = [];
  await tocar('Tentar de novo');
  await fireEvent.changeText(await screen.findByLabelText('E-mail do contador'), 'ana@');
  await act(async () => router.push('/contador'));
  respostas.contadores = [{ name: 'a1', emitente: 'e1', cpf: '23108587811', email: 'ana@exemplo.com', situacao: 'Ativo', aceito_em: '2026-12-20 10:00:00', razao_social: 'ALFA' }];
  await act(async () => router.back());
  expect(await screen.findByText('ana@exemplo.com, CPF 231.085.878-11. Com acesso desde 20/12/2026.')).toBeTruthy();
  expect(screen.getByLabelText('E-mail do contador').props.value).toBe('ana@');
});
