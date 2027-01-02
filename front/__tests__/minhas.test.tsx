import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

let mockLargura = 390;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({ __esModule: true, default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }) }));

// Minhas Cargas (#93, #127), no formato de rota.frete.carga.minhas (rota/frete/test_publicar_carga.py). Valores FICTÍCIOS.
const carga = {
  name: 'CARGA-1', empresa: 'E1', empresa_nome: 'EMBARCADORA FICTICIA LTDA', modalidade: 'Candidatura', origem: 'Goiânia/GO', destino: 'São Paulo/SP',
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', tipo_carga: 'Carga Geral', eixos: 3, veiculo_exigido: 'Carreta 3 eixos',
  produto: 'Arroz em sacas', peso_kg: 25000, valor: 4400, valor_anuncio: 'R$ 4.400,00, mais IBS e CBS, se houver', distancia_km: 780,
  piso: 4400, situacao: 'Publicada', motivo_da_pausa: null, caminhoes: 1, aceita_dividir: 0,
};
type Resposta = unknown | (() => unknown);
let minhas: Resposta;
let lidas = 0;
beforeEach(() => {
  lidas = 0;
  mockLargura = 390;
  globalThis.fetch = jest.fn(async (url: string) => {
    if (!url.split('?')[0].endsWith('carga.minhas')) return { json: async () => ({ message: {} }) };
    lidas++;
    const r = await (typeof minhas === 'function' ? minhas() : minhas);
    return { json: async () => (r instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) } : { message: r }) };
  }) as unknown as typeof fetch;
});
const abrir = () => renderRouter('./src/app', { initialUrl: '/frete/minhas' });
const naOrdem = () => screen.getAllByLabelText(/^Carga CARGA/).map((x) => x.props['aria-label']);

it('a Carga pausada vem primeiro, com o motivo, e as que terminaram ficam recolhidas', async () => {
  minhas = [
    { ...carga, name: 'CARGA-4' },
    { ...carga, name: 'CARGA-3', situacao: 'Vencida' },
    { ...carga, name: 'CARGA-2', situacao: 'Pausada', motivo_da_pausa: 'O piso da ANTT passou a ser R$ 4.790,00 e o valor anunciado é R$ 4.400,00. Informe pelo menos R$ 4.790,00 para voltar ao Mural.' },
    { ...carga, name: 'CARGA-1', situacao: 'Cancelada' },
  ];
  await abrir();
  expect(await screen.findByRole('heading', { name: 'Precisa de você' })).toBeTruthy();
  expect(naOrdem()).toEqual(['Carga CARGA-2', 'Carga CARGA-4']);
  expect(within(screen.getByLabelText('Carga CARGA-2')).getByText(/Informe pelo menos R\$ 4\.790,00 para voltar ao Mural/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Terminadas (2)' }));
  expect(naOrdem()).toEqual(['Carga CARGA-2', 'Carga CARGA-4', 'Carga CARGA-3', 'Carga CARGA-1']);
});

it('sem Carga nenhuma, a tela diz o que fazer, com um botão só', async () => {
  minhas = [];
  await abrir();
  expect(await screen.findByText('Você ainda não publicou nenhuma Carga')).toBeTruthy();
  expect(screen.getAllByRole('link', { name: 'Publicar Carga' })).toHaveLength(1);
});

it('enquanto busca, ela avisa; se falhar, tenta de novo; com o Frete desligado, só o aviso', async () => {
  let soltar = (_: unknown) => {};
  minhas = () => new Promise((pronto) => (soltar = pronto));
  const { unmount } = await abrir();
  expect(await screen.findByLabelText('Buscando as suas Cargas')).toBeTruthy();
  await act(async () => soltar(new Error('O servidor não respondeu.')));
  expect(screen.getByText('O servidor não respondeu.')).toBeTruthy();
  minhas = [carga];
  await fireEvent.press(screen.getByRole('button', { name: 'Tentar de novo' }));
  expect(await screen.findByLabelText('Carga CARGA-1')).toBeTruthy();
  expect(screen.queryByText('O servidor não respondeu.')).toBeNull();
  await unmount();
  minhas = new Error('O Frete ainda não está aberto.');
  await abrir();
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Tentar de novo' })).toBeNull();
  expect(screen.queryByRole('link', { name: 'Publicar Carga' })).toBeNull();
});

it('Minhas Cargas lê de novo ao voltar, e a leitura velha que chega depois não passa por cima da nova', async () => {
  const espera: ((r: unknown) => void)[] = [];
  minhas = () => new Promise((pronto) => espera.push(pronto));
  await abrir();
  await waitFor(() => expect(lidas).toBe(1));
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  await waitFor(() => expect(lidas).toBe(2));
  await act(async () => espera[1]([{ ...carga, situacao: 'Contratada' }]));
  await act(async () => espera[0]([carga]));
  expect(screen.getByText('Contratada')).toBeTruthy();
  expect(screen.queryByText('Publicada')).toBeNull();
});

it('no computador as Cargas vão em tabela, e o link diz o mesmo que a linha mostra', async () => {
  mockLargura = 1440;
  minhas = [{ ...carga, situacao: 'Parcialmente contratada', caminhoes: 3 }];
  await abrir();
  const link = await screen.findByRole('link', { name: 'Goiânia/GO para São Paulo/SP: Parcialmente contratada. R$ 4.400,00, mais IBS e CBS, se houver. 25 t de Arroz em sacas, em 3 caminhões. Candidatura. Coleta até 30/12/2026 18:00.' });
  expect(within(link).getByText('25 t de Arroz em sacas, em 3 caminhões')).toBeTruthy();
  for (const coluna of ['Rota', 'Carga', 'Coleta até', 'Situação', 'Valor']) expect(screen.getByText(coluna, { includeHiddenElements: true })).toBeTruthy();
});

it('no computador estreito a carga vai embaixo da rota: a coluna dela cortaria a palavra', async () => {
  mockLargura = 1280;
  minhas = [{ ...carga, situacao: 'Publicada' }];
  await abrir();
  expect(await screen.findByText(/de Arroz em sacas\. Candidatura$/)).toBeTruthy();
  expect(screen.queryByText('Carga', { includeHiddenElements: true })).toBeNull();
});
