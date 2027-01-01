import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

// Formato de rota.frete.avaliacao (rota/frete/test_reputacao.py). Nomes FICTÍCIOS.
const semMedia = { lado: 'Contratado', minimo: 5, avaliacoes: 0, media: null, criterios: null, concluidos: 1, cancelamentos: 0 };
const falta = {
  frete: 'F1', lado: 'Contratado', rota: 'Goiânia/GO para São Paulo/SP', outro_lado: 'LIMA FICTICIA', ate: '2027-01-26 23:59:59',
  criterios: { pagamento_em_dia: 'Pagamento em dia', espera: 'Espera', informacao_correta: 'Informação correta' },
};
const recebida = {
  sobre: 'Avaliacao do Frete', name: 'F1-Contratante', rota: 'Goiânia/GO para São Paulo/SP', notas: { Pontualidade: 2, Comunicação: 1 },
  contestar_ate: '2027-01-02 10:00:00', pode_contestar: true, contestacao: null,
};
const culpa = { sobre: 'Cancelamento do Frete', name: 'C1', rota: 'Brasília/DF para Salvador/BA', motivo: 'Veículo indisponível', conta: false, contestar_ate: '2026-12-27 10:00:00', pode_contestar: false, contestacao: null };
const tela = { reputacoes: [semMedia], a_avaliar: [falta], recebidas: [], culpas: [] };

let chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, any> = {};
beforeEach(() => {
  chamadas = [];
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = await respostas[metodo];
    if (r instanceof Error) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) }) };
    return { json: async () => ({ message: r ?? {} }) };
  }) as unknown as typeof fetch;
});
const abrir = async (r: Record<string, any>) => {
  respostas = r;
  await renderRouter('./src/app', { initialUrl: '/frete/reputacao' });
};
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;

test('avalia o outro lado de 1 a 5 em cada critério, e só envia com todos', async () => {
  await abrir({ minha: tela, avaliar: { ...tela, a_avaliar: [] } });
  const cartao = within(await screen.findByLabelText(/^Avaliar LIMA FICTICIA/));
  expect(cartao.getByText(/Avalie até 26\/01\/2027 23:59/)).toBeTruthy();
  await fireEvent.press(cartao.getByLabelText('Pagamento em dia: 5'));
  await fireEvent.press(cartao.getByLabelText('Espera: 2'));
  expect(cartao.queryByText('Enviar avaliação')).toBeNull();
  await fireEvent.press(cartao.getByLabelText('Informação correta: 4'));
  await fireEvent.press(cartao.getByLabelText('Enviar avaliação'));
  await waitFor(() => expect(enviado('avaliar')).toEqual({ frete: 'F1', notas: { pagamento_em_dia: 5, espera: 2, informacao_correta: 4 } }));
  expect(await screen.findByText('Nenhum Frete para avaliar agora.')).toBeTruthy();
});

test('sem o mínimo diz a partir de quantas a média aparece; com ele, mostra a média e os critérios', async () => {
  const comMedia = { ...semMedia, lado: 'Contratante', avaliacoes: 5, media: 4, criterios: { Espera: 3.6 }, concluidos: 9, cancelamentos: 2 };
  await abrir({ minha: { ...tela, reputacoes: [comMedia, semMedia] } });
  const contrata = within(await screen.findByLabelText('Reputação como quem contrata'));
  expect(contrata.getByText('4,0 de 5')).toBeTruthy(); // o número que a pessoa veio ver
  expect(contrata.getByText('Média de 5 avaliações.')).toBeTruthy();
  expect(contrata.getByText('3,6')).toBeTruthy();
  expect(contrata.getByText('9')).toBeTruthy();
  expect(contrata.getByText('2')).toBeTruthy();
  const leva = within(screen.getByLabelText('Reputação como quem leva a Carga'));
  expect(leva.getByText(/A média aparece a partir de 5/)).toBeTruthy();
  expect(leva.queryByText(/de 5$/)).toBeNull();
  expect(screen.getByText(/uma pessoa da plataforma responde/)).toBeTruthy();
});

test('contesta uma avaliação recebida e vê até quando a plataforma decide', async () => {
  const contestada = { ...recebida, pode_contestar: false, contestacao: { situacao: 'Aberta', decidir_ate: '2027-01-04 23:59:59', resposta: null } };
  await abrir({ minha: { ...tela, recebidas: [recebida] }, contestar: { ...tela, recebidas: [contestada] } });
  await fireEvent.press(await screen.findByLabelText('Contestar'));
  await fireEvent.changeText(screen.getByLabelText('O que aconteceu'), 'Cheguei na hora');
  await fireEvent.press(screen.getByLabelText('Enviar contestação'));
  await waitFor(() => expect(enviado('contestar')).toEqual({ sobre: 'Avaliacao do Frete', registro: 'F1-Contratante', texto: 'Cheguei na hora' }));
  expect(await screen.findByText(/a plataforma não decide, até 04\/01\/2027 23:59/)).toBeTruthy();
  expect(screen.queryByLabelText('Contestar')).toBeNull();
});

test('mostra a culpa que o outro lado pôs, se ela conta e a resposta da plataforma', async () => {
  const decidida = { ...culpa, name: 'C2', contestacao: { situacao: 'Retirada', decidir_ate: '2026-12-27 10:00:00', resposta: 'Conferido.' } };
  await abrir({ minha: { ...tela, culpas: [{ ...culpa, conta: true }, decidida] } });
  expect(await screen.findByText(/Veículo indisponível. Conta na sua Reputação/)).toBeTruthy();
  expect(screen.getByText(/Não está contando na sua Reputação/)).toBeTruthy();
  expect(screen.getByText(/aceitou a sua contestação: não conta mais. Conferido/)).toBeTruthy();
});

test('com dois Fretes para avaliar, cada botão diz de quem é, e o erro aparece no cartão certo', async () => {
  const outra = { ...falta, frete: 'F2', outro_lado: 'COSTA FICTICIA' };
  await abrir({ minha: { ...tela, a_avaliar: [falta, outra] }, avaliar: new Error('O prazo para avaliar acabou.') });
  const cartao = within(await screen.findByLabelText(/^Avaliar COSTA FICTICIA/));
  for (const c of ['Pagamento em dia', 'Espera', 'Informação correta']) await fireEvent.press(cartao.getByLabelText(`${c}: 5`));
  await fireEvent.press(cartao.getByRole('button', { name: /^Enviar avaliação, COSTA FICTICIA/ }));
  expect(await cartao.findByText('O prazo para avaliar acabou.')).toBeTruthy();
});

test('a leitura nova não apaga a nota escolhida nem o relato, e a que ficou para trás não traz de volta o avaliado', async () => {
  const depois = { ...tela, a_avaliar: [] };
  await abrir({ minha: { ...tela, recebidas: [recebida] }, avaliar: depois, meus: { fretes: [], candidaturas: [] } });
  await fireEvent.press(await screen.findByLabelText('Contestar'));
  await fireEvent.changeText(screen.getByLabelText('O que aconteceu'), 'Cheguei na hora');
  for (const c of ['Pagamento em dia', 'Espera', 'Informação correta']) await fireEvent.press(screen.getByLabelText(`${c}: 4`));
  let chegou = (_: unknown) => {};
  await act(async () => router.push('/frete/fretes'));
  const lidas = chamadas.filter((c) => c.metodo === 'minha').length;
  respostas.minha = new Promise((ok) => { chegou = ok; });
  await act(async () => router.back());
  await waitFor(() => expect(chamadas.filter((c) => c.metodo === 'minha').length).toBeGreaterThan(lidas));
  expect(screen.getByLabelText('O que aconteceu').props.value).toBe('Cheguei na hora');
  await fireEvent.press(screen.getByLabelText('Enviar avaliação'));
  await screen.findByText('Nenhum Frete para avaliar agora.');
  await act(async () => chegou(tela));
  expect(screen.getByText('Nenhum Frete para avaliar agora.')).toBeTruthy();
});

test('não abriu: diz o porquê e tenta de novo; com o Frete desligado, só o aviso', async () => {
  await abrir({ minha: new Error('O servidor não respondeu.') });
  respostas.minha = tela;
  await fireEvent.press(await screen.findByRole('button', { name: 'Tentar de novo' }));
  expect(await screen.findByLabelText(/^Avaliar LIMA FICTICIA/)).toBeTruthy();
  await abrir({ minha: new Error('O Frete ainda não está aberto.') });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
  expect(screen.queryAllByRole('button')).toEqual([]);
});

test('com duas avaliações completas, só a primeira tem o botão cheio', async () => {
  await abrir({ minha: { ...tela, a_avaliar: [falta, { ...falta, frete: 'F2', outro_lado: 'SOUZA FICTICIA' }] } });
  for (const quem of ['LIMA FICTICIA', 'SOUZA FICTICIA']) {
    const cartao = within(await screen.findByLabelText(new RegExp(`^Avaliar ${quem}`)));
    for (const criterio of Object.values(falta.criterios)) await fireEvent.press(cartao.getByLabelText(`${criterio}: 5`));
  }
  const cheio = (quem: string) => [screen.getByRole('button', { name: new RegExp(`^Enviar avaliação, ${quem}`) }).props.style].flat(5).some((x) => x?.backgroundColor);
  expect([cheio('LIMA FICTICIA'), cheio('SOUZA FICTICIA')]).toEqual([true, false]);
});

test('a leitura velha que falha depois da nova não põe erro sobre o que chegou', async () => {
  await abrir({ minha: tela });
  await screen.findByLabelText(/^Avaliar LIMA FICTICIA/);
  let falhar!: (r: Error) => void;
  respostas.minha = new Promise((ok) => (falhar = ok));
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back()); // esta leitura fica presa
  respostas.minha = tela;
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  await act(async () => falhar(new Error('O servidor não respondeu.')));
  expect(screen.getByLabelText(/^Avaliar LIMA FICTICIA/)).toBeTruthy();
  expect(screen.queryByText('O servidor não respondeu.')).toBeNull();
});
