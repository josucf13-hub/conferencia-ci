import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { Linking } from 'react-native';


// O CT-e já autorizado saiu com dado errado: complementar, substituto ou carta (rota/emissor/correcao.py).
jest.mock('../src/aparelho', () => ({
  assinatura: async (acao: string, referencia: string) => ({ 'X-Rota-Aparelho': `desafio.${acao}-${referencia}` }),
}));

const sim = { pode: true, motivo: null, ate: null, antes: null, so_o_ciot: false };
const chave = '5226'.padEnd(44, '1');
const paraCorrigir = {
  chave, numero: 12, grupo: null, valor: 1500, peso: 32000, valor_carga: 48000.5, substituto_ate: '2027-02-28 08:00:00', desacordo_ate: '2027-02-13 08:00:00',
  sem_substituto: null as string | null, sem_complementar: null, pagadores: {}, em_curso: null, feitas: [], mensagem: 'Olá. O CT-e número 12 saiu com erro.',
};
const encerrada = {
  acoes: { Cancelar: { ...sim, pode: false, motivo: 'A viagem já aconteceu.' }, 'Carta de correção': sim }, correcao: [paraCorrigir],
  name: 'NOTA-1', situacao: 'Encerrada', motivo_situacao: null, origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia',
  participantes: [{ papel: 'Remetente', nome: 'REMETENTE FICTICIO' }], nfes: [], pendencias: [] as string[], eventos: [], marca: null,
  documentos: [{ tipo: 'CT-e', situacao: 'Autorizado', numero: 12, chave }, { tipo: 'MDF-e', situacao: 'Encerrado', numero: 9, chave: '5226'.padEnd(44, '2') }],
};
const substituto = {
  ...encerrada, name: 'NOTA-2', situacao: 'Pronta para emitir', acoes: {}, correcao: [], documentos: [], so_estadia: 1, cte_substituido: chave,
  correcao_motivo: 'valor do frete informado a maior', valor_frete: 1200, toma: '0', peso: 32000, valor_carga: 48000.5,
};
const chamadas: { url: string; corpo?: Record<string, unknown> }[] = [];
function servidor(notas: Record<string, object>, recusa?: string) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const corpo = init?.body ? JSON.parse(init.body) : undefined;
    chamadas.push({ url, corpo });
    const nome = corpo?.nota ?? new URL(url, 'http://x').searchParams.get('nota');
    if (url.includes('correcao.preparar') && recusa) return { ok: false, status: 417, json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: recusa })]) }) };
    return { ok: true, status: 200, json: async () => ({ message: url.includes('correcao.preparar') ? { pedido: 'P1' } : url.includes('fila.resposta') ? { resultado: 'NOTA-2' } : url.includes('emissao.') ? notas[nome] ?? [] : [] }) };
  }) as unknown as typeof fetch;
}
const preparo = () => chamadas.find((c) => c.url.includes('correcao.preparar'))?.corpo;
const abrir = async () => {
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });
  await fireEvent.press(await screen.findByRole('button', { name: 'O CT-e saiu com dado errado' }));
};

it('cobrou a mais: pede o desacordo, prepara o substituto e abre a correção pronta para emitir', async () => {
  const link = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  servidor({ 'NOTA-1': encerrada, 'NOTA-2': substituto });
  await abrir();
  await fireEvent.press(screen.getByRole('radio', { name: 'O frete, cobrei a mais' }));
  expect(screen.getByText(/28\/02\/2027.*não dá para cancelar/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Pedir pelo WhatsApp' }));
  expect(link).toHaveBeenCalledWith(`https://wa.me/?text=${encodeURIComponent(paraCorrigir.mensagem)}`);
  await fireEvent.changeText(screen.getByLabelText(/Valor certo do frete inteiro/), '1.200,00');
  await fireEvent.press(screen.getByRole('button', { name: 'Quem paga já registrou: preparar' }));

  await waitFor(() => expect(preparo()).toEqual({ nota: 'NOTA-1', chave, motivo: 'valor_a_mais', valor: 1200 }));
  expect(await screen.findByText('Conferir o CT-e substituto')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Emitir' })).toBeTruthy();
  expect(screen.queryByLabelText('Peso (kg)')).toBeNull(); // a correção não abre o formulário
});

it('cobrou a menos: complementar, sem desacordo; e a recusa do servidor aparece', async () => {
  servidor({ 'NOTA-1': encerrada }, 'O valor certo do frete precisa ser maior.');
  await abrir();
  await fireEvent.press(screen.getByRole('radio', { name: 'O frete, cobrei a menos' }));
  expect(screen.queryByRole('button', { name: 'Pedir pelo WhatsApp' })).toBeNull();
  await fireEvent.changeText(screen.getByLabelText(/Valor certo do frete inteiro/), '1.400');
  await fireEvent.press(screen.getByRole('button', { name: 'Preparar o complementar' }));
  await waitFor(() => expect(preparo()).toMatchObject({ motivo: 'valor_a_menos', valor: 1400 }));
  expect(await screen.findByText(/precisa ser maior/)).toBeTruthy();
});

it('CT-e Simplificado cobrado a menos: vai no substituto, sem o desacordo de quem paga', async () => {
  servidor({ 'NOTA-1': { ...encerrada, simplificado: 1, correcao: [{ ...paraCorrigir, sem_complementar: 'O CT-e Simplificado não aceita complementar.' }] } });
  await abrir();
  await fireEvent.press(screen.getByRole('radio', { name: 'O frete, cobrei a menos' }));
  expect(screen.getByText(/Sai um CT-e substituto/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Pedir pelo WhatsApp' })).toBeNull();
  await fireEvent.changeText(screen.getByLabelText(/Valor certo do frete inteiro/), '1.900');
  await fireEvent.press(screen.getByRole('button', { name: 'Preparar o substituto' }));
  await waitFor(() => expect(preparo()).toMatchObject({ motivo: 'valor_a_menos', valor: 1900 }));
});

it('fora do prazo, sem outro pagador ou com as partes erradas, a tela diz por que e não oferece o botão', async () => {
  servidor({ 'NOTA-1': { ...encerrada, correcao: [{ ...paraCorrigir, sem_substituto: 'Passou o prazo: 60 dias.' }] } });
  await abrir();
  await fireEvent.press(screen.getByRole('radio', { name: 'O peso ou o valor da carga' }));
  expect(screen.getByText('Passou o prazo: 60 dias.')).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'Remetente, destinatário, cidade ou data' }));
  expect(screen.getByText(/Isso não se corrige depois da viagem/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /preparar/i })).toBeNull();
  await fireEvent.press(screen.getByRole('radio', { name: 'Outra informação escrita' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Fazer a carta de correção' }));
  expect(screen.queryByText('O que saiu errado?')).toBeNull();
});

it('enquanto a Nota não chega, não abre formulário vazio para digitar', async () => {
  servidor({ 'NOTA-1': { ...encerrada, situacao: 'Rascunho', documentos: [], correcao: [], acoes: {} } });
  const responder = globalThis.fetch;
  let soltar = () => {};
  const espera = new Promise<void>((ok) => (soltar = ok));
  globalThis.fetch = (async (...pedido: Parameters<typeof fetch>) => {
    if (String(pedido[0]).includes('emissao.ler')) await espera;
    return responder(...pedido);
  }) as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/nota?nome=NOTA-1' });

  expect(await screen.findByLabelText('Abrindo a nota')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Conferir' })).toBeNull();
  soltar();
  expect(await screen.findByRole('heading', { name: 'Confira a sua Nota' })).toBeTruthy();
  expect(screen.queryByLabelText('Abrindo a nota')).toBeNull();
});
