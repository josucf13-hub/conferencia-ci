import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// A escolha do Caminhoneiro e o lado da Empresa (#103). O que o aparelho faz está em nativo/localizacao.test.ts.
const mockApp = { TEM: true, ligada: jest.fn(), mudouOTexto: jest.fn(), ligar: jest.fn(), desligar: jest.fn(), acertar: jest.fn(async () => {}), enviarPontos: jest.fn(async () => {}) };
jest.mock('../src/localizacao', () => ({
  get TEM() { return mockApp.TEM; },
  ligada: () => mockApp.ligada(),
  mudouOTexto: (empregado?: boolean) => mockApp.mudouOTexto(empregado),
  ligar: (empregado: boolean) => mockApp.ligar(empregado),
  desligar: () => mockApp.desligar(),
  acertar: () => mockApp.acertar(),
  enviarPontos: () => mockApp.enviarPontos(),
}));
// O armazém vazio, sem o IndexedDB, que trava o `act` (o porquê está em nota-sem-sinal.test.tsx).
jest.mock('../src/rascunho-guardado', () => ({ guardar: async () => {}, listar: async () => [], remover: async () => {}, apagarTudo: async () => {} }));
let mockMapa: any;
jest.mock('../src/mapa-ao-abrir', () => ({
  Mapa: (props: any) => {
    mockMapa = props;
    return null;
  },
}));

// Formato de rota.frete.localizacao e rota.frete.viagem (rota/frete/test_localizacao.py). Valores FICTÍCIOS.
const parada = (ordem: number, tipo: string, mais = {}) => ({
  parada: `P${ordem}`, ordem, tipo, situacao: 'Pendente', cep: '74000-000', endereco: 'Rua Fictícia, 10', municipio: tipo === 'Coleta' ? 'Goiânia' : 'São Paulo',
  uf: tipo === 'Coleta' ? 'GO' : 'SP', janela_inicio: '2026-12-30 08:00:00', janela_fim: '2026-12-30 18:00:00', chegada: null, saida: null, ...mais,
});
const registro = { name: 'R1', hora: '2026-12-30 09:00:00', offline: 0, recebido_em: '2026-12-30 09:00:00', distancia_m: 40, contestavel: 0, motivos: '' };
const daEmpresa = {
  name: 'V1', frete: 'F1', carga: 'CARGA-1', situacao: 'Em trânsito', rota: 'Goiânia/GO para São Paulo/SP', faltam: [], dirijo: false, contratante_nome: 'EMBARCADORA FICTICIA',
  contratado: { nome: 'ZE DA ESTRADA' }, placas: 'ABC1D23',
  paradas: [parada(1, 'Coleta', { situacao: 'Concluída', chegada: registro, saida: registro, previsao: null, atrasada: false }), parada(2, 'Entrega', { previsao: '2026-12-30 19:30:00', atrasada: true })],
};
const tela = { dias: 45, consultas: [{ name: 'C1', quando: '2026-12-30 10:15:00', papel: 'Gestor', empresa: 'EMBARCADORA FICTICIA', rota: 'Goiânia/GO para São Paulo/SP' }] };

let respostas: Record<string, any> = {};
let chamadas: { metodo: string; corpo: any }[] = [];
const feitas = (metodo: string) => chamadas.filter((c) => c.metodo === metodo).map((c) => c.corpo);
beforeEach(() => {
  chamadas = [];
  respostas = { tela, escolher: { ligada: 1 }, abrir: { agora: '2026-12-30 09:00:00.000000', viagem: null } };
  Object.assign(mockApp, { TEM: true });
  mockApp.ligada.mockReset().mockResolvedValue(false);
  mockApp.mudouOTexto.mockReset().mockResolvedValue(false);
  mockApp.ligar.mockReset().mockResolvedValue(undefined);
  mockApp.desligar.mockReset().mockResolvedValue(undefined);
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = respostas[metodo];
    return { json: async () => (r instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) } : { message: r ?? {} }) };
  }) as unknown as typeof fetch;
});
const abrir = (initialUrl = '/frete/localizacao') => renderRouter('./src/app', { initialUrl });
const botao = (name: string) => screen.findByRole('button', { name });

test('explica antes de pedir: o que coleta, para quê, com o app fechado, quem vê, por quanto tempo, e que é opcional', async () => {
  await abrir();
  await botao('Concordo em compartilhar');
  const ler = (n: any): string => (typeof n === 'string' ? n : (n.children ?? []).map(ler).join(' '));
  const texto = ler(screen.toJSON());
  for (const parte of [/coleta a sua localização/, /mesmo com o app fechado, em segundo plano ou com a tela apagada/, /mostrar à Empresa do Frete/, /15 minutos ou 5 km/, /Quem vê/, /45 dias/, /o app funciona igual/])
    expect(texto).toMatch(parte);
  expect(await screen.findByText('30/12/2026 10:15: EMBARCADORA FICTICIA (Gestor). Frete de Goiânia/GO para São Paulo/SP.')).toBeTruthy();
  expect(mockApp.ligar).not.toHaveBeenCalled(); // abrir a tela não pede nada
});

test('Agora não: nada é pedido, gravado nem enviado', async () => {
  await abrir();
  await fireEvent.press(await botao('Agora não'));
  expect(await screen.findByText(/Nada é coletado no trajeto/)).toBeTruthy();
  expect([mockApp.ligar.mock.calls.length, feitas('escolher')]).toEqual([0, []]);
});

test('concordar pede ao sistema, grava a escolha com a versão do texto, e parar desliga', async () => {
  await abrir();
  await fireEvent.press(await botao('Concordo em compartilhar'));
  await fireEvent.press(await botao('Parar de compartilhar'));
  expect(await botao('Concordo em compartilhar')).toBeTruthy();
  expect(mockApp.desligar).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(feitas('escolher')).toEqual([{ ligada: true, texto: '2026-12-25.2' }, { ligada: false, texto: '2026-12-25.2' }]));
});

test('quem aceitou o texto antigo lê o que mudou e aceita de novo (#108)', async () => {
  mockApp.mudouOTexto.mockResolvedValue(true);
  await abrir();
  expect(await screen.findByText(/A explicação mudou desde que você aceitou.*cancelado no caminho.*Nada é coletado até você ler e concordar de novo/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Parar de compartilhar' })).toBeNull();
  await fireEvent.press(await botao('Concordo em compartilhar'));
  await botao('Parar de compartilhar');
  expect(screen.queryByText(/A explicação mudou/)).toBeNull();
  expect(feitas('escolher')).toEqual([{ ligada: true, texto: '2026-12-25.2' }]);
});

test('o empregado lê que a empresa pode perceber, que a escolha é dele, e aceita a versão dele', async () => {
  mockApp.mudouOTexto.mockImplementation(async (empregado) => !!empregado); // aceitou o texto geral antes da marca
  mockApp.ligada.mockResolvedValue(true);
  respostas.tela = { ...tela, empregado: true };
  await abrir();
  expect(await screen.findByText(/O que é novo: uma empresa marcou você como motorista empregado/)).toBeTruthy();
  expect(screen.getByText(/Compartilhar é escolha sua, também como motorista empregado: a empresa não pode exigir isso pelo app.*pode perceber que a sua posição não aparece/)).toBeTruthy();
  expect(screen.queryByText(/a Empresa não é avisada da sua escolha/)).toBeNull();
  expect(screen.queryByRole('button', { name: 'Parar de compartilhar' })).toBeNull();
  await fireEvent.press(await botao('Concordo em compartilhar'));
  await botao('Parar de compartilhar');
  expect(mockApp.ligar).toHaveBeenCalledWith(true);
  expect(feitas('escolher')).toEqual([{ ligada: true, texto: '2026-12-25.3' }]);
});

test('"Agora não" com o texto novo desliga de vez', async () => {
  mockApp.mudouOTexto.mockResolvedValue(true);
  await abrir();
  await screen.findByText(/A explicação mudou/);
  await fireEvent.press(await botao('Agora não'));
  await waitFor(() => expect(feitas('escolher')).toEqual([{ ligada: false, texto: '2026-12-25.2' }]));
  expect(mockApp.desligar).toHaveBeenCalledTimes(1);
  expect(screen.queryByText(/A explicação mudou/)).toBeNull();
});

test('na Viagem, quem dirige lê que precisa aceitar de novo', async () => {
  mockApp.mudouOTexto.mockResolvedValue(true);
  respostas.abrir.viagem = { ...daEmpresa, dirijo: true };
  await abrir('/frete/viagem?f=F1');
  expect(await screen.findByText(/Nada é compartilhado até você aceitar de novo/)).toBeTruthy();
});

test('negada no sistema ou sem gravar a escolha: não liga', async () => {
  mockApp.ligar.mockRejectedValueOnce(new Error('O aparelho não deixou ver a localização.'));
  await abrir();
  await fireEvent.press(await botao('Concordo em compartilhar'));
  expect(await screen.findByText('O aparelho não deixou ver a localização.')).toBeTruthy();
  expect(feitas('escolher')).toEqual([]);
  respostas.escolher = new Error('O servidor está fora do ar.');
  await fireEvent.press(await botao('Concordo em compartilhar'));
  expect(await screen.findByText('O servidor está fora do ar.')).toBeTruthy();
  expect(mockApp.desligar).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('button', { name: 'Parar de compartilhar' })).toBeNull();
});

test('no navegador não há o que ligar, e quem consultou continua à vista', async () => {
  mockApp.TEM = false;
  await abrir();
  expect(await screen.findByText(/use o app instalado/)).toBeTruthy();
  expect(await screen.findByText(/EMBARCADORA FICTICIA/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Concordo em compartilhar' })).toBeNull();
});

test('a Empresa vê a previsão e o atraso, e a posição só no toque, num mapa que não se mexe', async () => {
  respostas.abrir.viagem = daEmpresa;
  respostas.ver = { posicao: { latitude: -18.92, longitude: -48.28, precisao_m: 30, simulada: 0, hora: '2026-12-30 12:00:00' } };
  await abrir('/frete/viagem?f=F1');
  expect(await screen.findByText('Previsão de chegada: 30/12/2026 19:30. Atrasada: a janela ia até 30/12/2026 18:00.')).toBeTruthy();
  expect(feitas('ver')).toEqual([]);
  await fireEvent.press(await botao('Ver onde está o caminhão'));
  expect(await screen.findByText('Última posição: 30/12/2026 12:00, com erro de até 30 m.')).toBeTruthy();
  expect(feitas('ver')).toEqual([{ viagem: 'V1' }]);
  expect(mockMapa).toMatchObject({ centro: { latitude: -18.92, longitude: -48.28 } });
  expect(mockMapa.mover).toBeUndefined();
});

test('sem posição, a Empresa lê a mesma frase para quem não compartilha e para quem está sem sinal', async () => {
  respostas.abrir.viagem = daEmpresa;
  respostas.ver = { posicao: null };
  await abrir('/frete/viagem?f=F1');
  await fireEvent.press(await botao('Ver onde está o caminhão'));
  expect(await screen.findByText(/Não há posição para mostrar agora/)).toBeTruthy();
  expect(screen.queryByText(/recus|neg/i)).toBeNull();
});

test('antes do Liberado e depois da última chegada, a Empresa não tem o botão da posição', async () => {
  respostas.abrir.viagem = { ...daEmpresa, situacao: 'Na entrega', paradas: [daEmpresa.paradas[0], { ...daEmpresa.paradas[1], situacao: 'Chegou', chegada: registro }] };
  await abrir('/frete/viagem?f=F1');
  expect(await screen.findByText(/2\. Entrega em São Paulo/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Ver onde está o caminhão' })).toBeNull();
});

test('a explicação aceita continua palavra por palavra, com o desenho novo (#127)', async () => {
  await abrir();
  await botao('Agora não');
  for (const frase of [
    'Se você concordar, o Fechou Frete coleta a sua localização para mostrar à Empresa do Frete onde a carga está e calcular a hora de chegada, mesmo com o app fechado, em segundo plano ou com a tela apagada.',
    'Se o Frete for cancelado no caminho, o último ponto também mostra até onde o caminhão foi, para a conta do trecho feito.',
    'Quando: só da hora em que você registra Liberado na primeira coleta até registrar Cheguei na última entrega. É um ponto a cada 15 minutos ou 5 km. Enquanto isso, o celular mostra um aviso.',
    'Quem vê: só a Empresa que contratou este Frete e a Transportadora dele, se houver. Cada consulta aparece aqui embaixo. Não é usada para propaganda.',
    'Por quanto tempo: os pontos são apagados 45 dias depois da entrega, ou quando terminar uma Ocorrência ou um processo que dependa deles. Sem sinal, ficam cifrados neste aparelho até o envio.',
    'Você escolhe: sem compartilhar, o app funciona igual, e a Empresa não é avisada da sua escolha. Dá para parar a qualquer hora, nesta tela.',
  ]) expect(await screen.findByText(frase)).toBeTruthy();
});
