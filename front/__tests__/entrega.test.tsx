import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// Formato de rota.frete.recebedor (rota/frete/test_entrega.py). Valores FICTÍCIOS.
const entrega = {
  entrega: 'C1', destinatario: 'MERCADO FICTICIO', nfe: 1234, rota: 'Goiânia/GO para São Paulo/SP', produto: 'Soja', placas: 'ABC1D23', endereco: 'Av. Fictícia, 20',
  municipio: 'São Paulo', uf: 'SP', janela_inicio: '2026-12-30 08:00:00', janela_fim: '2026-12-30 18:00:00', chegou_em: '2026-12-30 09:00:00', situacao: 'Chegou',
  confirmada_em: null, ressalva: null,
};
const minhas = { cadastros: [{ razao_social: 'MERCADO FICTICIO', situacao: 'Ativo' }], entregas: [entrega], equipe: [] };
let chamadas: { metodo: string; corpo: any }[] = [];
let respostas: Record<string, any> = {};
beforeEach(() => {
  chamadas = [];
  respostas = {};
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = await respostas[metodo];
    if (r instanceof Error) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) }) };
    return { json: async () => ({ message: Array.isArray(r) ? r.shift() : r }) };
  }) as unknown as typeof fetch;
});
const abrir = (url: string) => renderRouter('./src/app', { initialUrl: url });
const botao = (name: string) => screen.findByRole('button', { name });

test('sem login o link manda entrar', async () => {
  respostas.abrir = { entrar: true };
  await abrir('/frete/entrega?c=codigo');
  await screen.findByRole('link', { name: 'Entrar' });
  expect(chamadas[0]).toEqual({ metodo: 'abrir', corpo: { codigo: 'codigo', nome: '' } });
});

test.each([
  ['/frete/entrega?c=codigo', 'abrir'], ['/frete/entrega', 'minhas'], ['/frete/motorista?convite=codigo', 'abrir_convite'],
])('depois de entrar, volta direto ao link do e-mail: %s', async (link, metodo) => {
  respostas = { [metodo]: { entrar: true }, pedir_codigo: { enviado: true, destino: 'm***@exemplo.com' }, entrar: { situacao: 'Verificada' } };
  await abrir(link);
  await fireEvent.press(await screen.findByRole('link', { name: 'Entrar' }));
  await fireEvent.changeText(await screen.findByLabelText('CPF'), '529.982.247-25');
  await fireEvent.press(await botao('Já tenho conta'));
  await fireEvent.changeText(await screen.findByLabelText('Código'), '123456'); // o sexto número já entra
  await waitFor(() => expect((screen as unknown as { getPathnameWithParams: () => string }).getPathnameWithParams()).toBe(link));
});

test('na primeira vez diz o nome e confirma com ressalva', async () => {
  respostas = {
    abrir: [{ precisa_nome: true, destinatario: 'MERCADO FICTICIO' }, minhas],
    confirmar: { ...minhas, entregas: [{ ...entrega, situacao: 'Confirmada', confirmada_em: '2026-12-30 09:30:00', ressalva: 'Dois sacos rasgados' }] },
  };
  await abrir('/frete/entrega?c=codigo');
  await fireEvent.press(await botao('Continuar'));
  expect(await screen.findByRole('alert')).toHaveTextContent('Escreva o seu nome.');
  await fireEvent.changeText(screen.getByLabelText('Seu nome'), 'Maria da Doca');
  await fireEvent.press(await botao('Continuar'));
  await fireEvent.press(await botao('Recebi com ressalva'));
  expect(screen.queryByRole('button', { name: 'Confirmar com esta ressalva' })).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('O que faltou ou chegou com problema'), 'Dois sacos rasgados');
  await fireEvent.press(screen.getByRole('button', { name: 'Voltar' })); // voltar não apaga o que ele escreveu
  await fireEvent.press(await botao('Recebi com ressalva'));
  await fireEvent.press(await botao('Confirmar com esta ressalva'));
  await screen.findByText(/com ressalva: Dois sacos rasgados/);
  expect(chamadas.find((c) => c.metodo === 'confirmar')!.corpo).toEqual({ entrega: 'C1', ressalva: 'Dois sacos rasgados' });
  expect(screen.queryByText(/R\$/)).toBeNull();
});

test('quem aprova vê o pedido e aprova', async () => {
  const equipe = [{ recebedor: 'R1', razao_social: 'MERCADO FICTICIO', nome: 'Maria', situacao: 'Ativo', sou_eu: true }, { recebedor: 'R2', razao_social: 'MERCADO FICTICIO', nome: 'João', situacao: 'Pendente', sou_eu: false }];
  respostas = { minhas: { ...minhas, entregas: [], equipe }, aprovar: { ...minhas, equipe: [equipe[0]] } };
  await abrir('/frete/entrega');
  await fireEvent.press(await botao('Aprovar João'));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'aprovar')?.corpo).toEqual({ recebedor: 'R2' }));
  expect(screen.queryByRole('button', { name: 'Remover Maria' })).toBeNull();
});

test('quem nunca ouviu falar do app lê por que recebeu o link antes de entrar', async () => {
  respostas.abrir = { entrar: true };
  await abrir('/frete/entrega?c=codigo');
  expect(await screen.findByText('Por que recebi este link?')).toBeTruthy();
  expect(screen.getByText(/O seu e-mail está na nota fiscal da mercadoria/)).toBeTruthy();
  expect(screen.getByText(/Se preferir, assine só o canhoto/)).toBeTruthy();
});

const artigos = () => screen.getAllByLabelText(/^NF-e \d+$/).map((a) => a.props['aria-label'] ?? a.props.accessibilityLabel);
const aCaminho = { ...entrega, entrega: 'C2', nfe: 2222, municipio: 'Santos', chegou_em: null, situacao: 'A caminho' };
const confirmada = { ...entrega, entrega: 'C3', nfe: 3333, situacao: 'Confirmada', confirmada_em: '2026-12-29 09:30:00' };

test('com várias entregas, a que já chegou vem primeiro, a confirmada fica recolhida, e cada botão diz de qual NF-e é', async () => {
  respostas = { minhas: { ...minhas, entregas: [confirmada, aCaminho, entrega] } };
  await abrir('/frete/entrega');
  await botao('Recebi sem ressalva, NF-e 1234');
  await botao('Recebi com ressalva, NF-e 2222');
  expect(artigos()).toEqual(['NF-e 1234', 'NF-e 2222']);
  await fireEvent.press(await botao('Já confirmadas (1)'));
  expect(artigos()).toEqual(['NF-e 1234', 'NF-e 2222', 'NF-e 3333']);
});

test('depois de confirmar, diz que deu certo e a entrega continua à vista', async () => {
  respostas = { minhas, confirmar: { ...minhas, entregas: [{ ...entrega, situacao: 'Confirmada', confirmada_em: '2026-12-30 09:30:00' }] } };
  await abrir('/frete/entrega');
  await fireEvent.press(await botao('Recebi sem ressalva'));
  await fireEvent.press(await botao('Confirmar o recebimento'));
  expect(await screen.findByText('Entrega confirmada. Quem leva a carga já foi avisado.')).toBeTruthy();
  expect(chamadas.find((c) => c.metodo === 'confirmar')!.corpo).toEqual({ entrega: 'C1' });
  expect(artigos()).toEqual(['NF-e 1234']);
  expect(screen.queryByRole('button', { name: 'Recebi sem ressalva' })).toBeNull();
});

const sairEVoltar = async (enquantoFora: () => void) => {
  await act(async () => router.push('/frete/fretes'));
  enquantoFora();
  await act(async () => router.back());
};

test('ao voltar para a tela lê de novo: a ressalva digitada fica e o nome pela metade não vai', async () => {
  respostas = { abrir: { precisa_nome: true, destinatario: 'MERCADO FICTICIO' } };
  await abrir('/frete/entrega?c=codigo');
  await fireEvent.changeText(await screen.findByLabelText('Seu nome'), 'Mar');
  await sairEVoltar(() => {});
  await waitFor(() => expect(chamadas.filter((c) => c.metodo === 'abrir').map((c) => c.corpo.nome)).toEqual(['', '']));
  expect(screen.getByLabelText('Seu nome').props.value).toBe('Mar');

  await sairEVoltar(() => { respostas.abrir = { ...minhas, entregas: [{ ...entrega, situacao: 'A caminho', chegou_em: null }] }; });
  await fireEvent.press(await botao('Recebi com ressalva'));
  await fireEvent.changeText(screen.getByLabelText('O que faltou ou chegou com problema'), 'Dois sacos');
  await sairEVoltar(() => { respostas.abrir = minhas; });
  expect(await screen.findByText('O caminhão chegou')).toBeTruthy();
  expect(screen.getByLabelText('O que faltou ou chegou com problema').props.value).toBe('Dois sacos');
});

test('a leitura que ficou para trás não desfaz a confirmação na tela', async () => {
  respostas = { minhas, confirmar: { ...minhas, entregas: [{ ...entrega, situacao: 'Confirmada', confirmada_em: '2026-12-30 09:30:00' }] } };
  await abrir('/frete/entrega');
  await botao('Recebi sem ressalva');
  let chegou = (_: unknown) => {};
  await sairEVoltar(() => { respostas.minhas = new Promise((ok) => { chegou = ok; }); });
  await fireEvent.press(await botao('Recebi sem ressalva'));
  await fireEvent.press(await botao('Confirmar o recebimento'));
  await screen.findByText(/Entrega confirmada/);
  await act(async () => chegou(minhas));
  expect(screen.queryByRole('button', { name: 'Recebi sem ressalva' })).toBeNull();
});

test('com o Frete desligado, só o aviso', async () => {
  respostas = { minhas: new Error('O Frete ainda não está aberto.') };
  await abrir('/frete/entrega');
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
  expect(screen.queryAllByRole('button')).toEqual([]);
});

test('o número da NF-e está escrito na placa, não só para o leitor de tela', async () => {
  respostas.minhas = minhas;
  await abrir('/frete/entrega');
  expect(await screen.findByText('1234')).toBeTruthy();
});

test('"Recebi sem ressalva" pergunta antes de gravar, diz o que se confirma, e dá para voltar', async () => {
  respostas = { minhas, confirmar: { ...minhas, entregas: [{ ...entrega, situacao: 'Confirmada', confirmada_em: '2026-12-30 09:30:00' }] } };
  await abrir('/frete/entrega');
  await fireEvent.press(await botao('Recebi sem ressalva'));
  expect(chamadas.some((c) => c.metodo === 'confirmar')).toBe(false);
  expect(screen.getByRole('alert')).toHaveTextContent('Chegou tudo certo? Você confirma que recebeu Soja, NF-e 1234, sem falta e sem dano. A confirmação não se desfaz.');
  await fireEvent.press(await botao('Voltar'));
  expect(screen.queryByRole('button', { name: 'Confirmar o recebimento' })).toBeNull();
  await fireEvent.press(await botao('Recebi sem ressalva'));
  await fireEvent.press(await botao('Confirmar o recebimento'));
  await waitFor(() => expect(chamadas.filter((c) => c.metodo === 'confirmar').map((c) => c.corpo)).toEqual([{ entrega: 'C1' }]));
});
