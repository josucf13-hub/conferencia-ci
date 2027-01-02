import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { mudarPapel } from '../src/papel';
import { apagarTudo } from '../src/rascunho-guardado';

const mockVoz = { speak: jest.fn(), stop: jest.fn(async () => {}) };
jest.mock('expo-speech', () => ({ speak: (...a: unknown[]) => mockVoz.speak(...a), stop: () => mockVoz.stop() }));
let mockLargura = 390;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({ __esModule: true, default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }) }));
// O armazém é um Map, e o `online` da janela, um EventTarget, como em viagem.test.tsx.
jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>) => void lista.set(id, corpo),
    listar: async () => [...lista].map(([id, corpo]) => ({ id, corpo })),
    remover: async (id: string) => void lista.delete(id),
    apagarTudo: async () => lista.clear(),
    assumirAparelho: async () => {},
  };
});
const janela = new EventTarget();
Object.assign(globalThis, {
  addEventListener: janela.addEventListener.bind(janela), removeEventListener: janela.removeEventListener.bind(janela), dispatchEvent: janela.dispatchEvent.bind(janela),
});
const voltarOSinal = () => act(async () => void janela.dispatchEvent(new Event('online')));
beforeEach(async () => {
  await apagarTudo();
  mockLargura = 390;
  mockVoz.speak.mockClear();
});

// Formato de rota.frete.cadastro.entrar (rota/frete/test_entrar_no_frete.py).
const semCnh = {
  papel: 'Caminhoneiro',
  apto: false,
  validacoes: [
    { nome: 'RNTRC', situacao: 'Em conferência', texto: 'Uma pessoa da nossa equipe está conferindo.' },
    { nome: 'CNH', situacao: 'Falta', texto: 'Informe a sua CNH.' },
    { nome: 'Veículo', situacao: 'Em ordem', texto: 'Caminhão cadastrado.' },
  ],
  aviso: null,
  cnh: null,
  entidade: 'Entidade A',
  entidade_situacao: 'Recusado',
};
const emOrdem = {
  ...semCnh,
  apto: true,
  validacoes: semCnh.validacoes.map((v) => ({ ...v, situacao: 'Em ordem', texto: 'Conferido.' })),
  cnh: { numero: '01234567890', categoria: 'AE', validade: '2030-05-10' },
};

const chamadas: { url: string; corpo?: unknown }[] = [];
let comSinal = true;
/** A resposta de cada método, pelo fim do nome ("pagamento.meus" antes de "meus"). Um Error é a recusa do servidor; uma promessa, a resposta que demora. */
let respostas: Record<string, unknown> = {};
function servidor(novas: Record<string, unknown>) {
  chamadas.length = 0;
  comSinal = true;
  respostas = novas;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    if (!comSinal) throw new TypeError('Failed to fetch');
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const metodo = url.split('?')[0].split('.');
    const r = respostas[metodo.slice(-2).join('.')] ?? respostas[metodo.at(-1)!] ?? (/moderacao/.test(url) ? [] : {});
    return { json: async () => {
      const dada = await r;
      return dada instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: dada.message })]) } : { message: dada };
    } };
  }) as unknown as typeof fetch;
}
const SEM_PAPEL = 'Faça primeiro o seu cadastro, na tela Documentos ou na tela Empresa.'; // rota/frete/papel.py
const FECHADO = 'O Frete ainda não está aberto.';

it('mostra o que falta, confere a CNH e libera; a recusa da Entidade não impede', async () => {
  servidor({ entrar: semCnh, salvar_cnh: emOrdem });
  await renderRouter('./src/app', { initialUrl: '/frete' });

  expect(await screen.findByText('Você ainda não pode trabalhar no Frete.')).toBeTruthy();
  expect(screen.getByText('RNTRC')).toBeTruthy();
  expect(screen.getByText('Em conferência')).toBeTruthy();
  expect(screen.getByText('Uma pessoa da nossa equipe está conferindo.')).toBeTruthy();
  expect(screen.getByText(/Entidade A \(Recusado\).*não impede você de trabalhar/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Número de registro da CNH'), '01234567890');
  await fireEvent.press(screen.getByRole('radio', { name: 'AE' }));
  await fireEvent.changeText(screen.getByLabelText('Validade (dia/mês/ano)'), '10/05/2030');
  let soltar!: (r: unknown) => void;
  respostas.entrar = new Promise((pronto) => (soltar = pronto)); // o sinal volta, e a leitura de antes da CNH demora
  await voltarOSinal();
  respostas.entrar = emOrdem;
  await fireEvent.press(screen.getByRole('button', { name: 'Conferir a CNH' }));
  await act(async () => soltar(semCnh));

  expect(await screen.findByText('Seu cadastro está em ordem para o Frete.')).toBeTruthy();
  const envio = chamadas.find((c) => c.url.endsWith('salvar_cnh'));
  expect(envio?.corpo).toEqual({ numero: '01234567890', categoria: 'AE', validade: '2030-05-10' });
  expect(screen.getByLabelText('Validade (dia/mês/ano)').props.value).toBe('10/05/2030');
});

it('com o cadastro de produtor rural desligado, o Início não oferece publicar: o servidor recusa', async () => {
  const aviso = 'O cadastro de produtor rural com CPF está desligado. O que você já contratou segue até o fim.';
  servidor({ entrar: { papel: 'Gestor', validacoes: [], apto: false, produtor: true, aviso } });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText(aviso)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Meus Fretes' })).toBeTruthy();
  expect(screen.queryByRole('link', { name: 'Publicar uma Carga' })).toBeNull();
});

it('o produtor rural não vê o link de pagar o plano de outros; a Empresa com CNPJ vê', async () => {
  for (const produtor of [true, undefined]) {
    servidor({ entrar: { papel: 'Gestor', apto: true, validacoes: [], produtor } });
    const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete' });
    expect(await screen.findByText('Minhas Cargas')).toBeTruthy();
    expect(!!screen.queryByText('Pagar o plano de Caminhoneiros')).toBe(!produtor);
    await unmount();
  }
});

it('a Empresa entra liberada, sem formulário de CNH', async () => {
  servidor({ entrar: { papel: 'Gestor', apto: true, validacoes: [] } });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText('Seu cadastro está em ordem para o Frete.')).toBeTruthy();
  expect(screen.queryByLabelText('Número de registro da CNH')).toBeNull();
});

it.each([
  [true, 1],
  [false, 0],
])('com o Frete ligado = %s, a entrada aparece depois do login', async (frete, quantos) => {
  (globalThis as { rota?: unknown }).rota = { frete };
  servidor({ pedir_codigo: {}, entrar: { situacao: 'Verificada' } });
  await renderRouter('./src/app', { initialUrl: '/entrar' });
  await fireEvent.changeText(await screen.findByLabelText('CPF'), '52998224725');
  await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
  await fireEvent.changeText(await screen.findByLabelText('Código'), '123456'); // o sexto número já entra
  // Quem entra segue direto ao Início, e é ele que leva ao Frete.
  expect(await screen.findByText('Sou contador')).toBeTruthy();
  expect(screen).toHavePathname('/inicio');
  expect(screen.queryAllByText('Abrir o Frete')).toHaveLength(quantos);
  delete (globalThis as { rota?: unknown }).rota;
});

// --- o Início com o desenho (#127) ---
/** Os textos da tela, na ordem em que aparecem. */
const textos = () => screen.getAllByText(/./).map((t) => [t.props.children].flat().join(''));
const titulos = () => screen.getAllByRole('heading').map((t) => t.props.children);
const naOrdem = (...quais: (string | RegExp)[]) => {
  const todos = textos();
  const lugares = quais.map((q) => todos.findIndex((t) => (q instanceof RegExp ? q.test(t) : q === t)));
  expect(lugares).not.toContain(-1);
  expect(lugares).toEqual([...lugares].sort((a, b) => a - b));
};
const parcela = { situacao: 'A pagar', valor: 4200, vence_em: '2099-01-12 23:59:59' };
const fechado = {
  name: 'F1', carga: 'C1', situacao: 'Contratado', rota: 'Goiânia/GO para Araguari/MG', lado: 'Contratante', coleta_inicio: '2099-01-10 08:00:00', coleta_fim: '2099-01-10 14:00:00',
  contratante_nome: 'LIMA FICTICIA', contratado: { nome: 'JOAO FICTICIO' }, faltam: ['CIOT'], a_encerrar: [], valor: 6000,
};
const doMural = { name: 'C9', origem: 'Goiânia/GO', destino: 'Rio Verde/GO', valor_anuncio: 'R$ 4.300,00, mais IBS e CBS, se houver', coleta_fim: '2099-01-15 12:00:00', peso_kg: 28000, produto: 'Milho' };

it('a primeira Carga do Mural tem o Ouvir, e o selo do piso some na que aceita dividir o caminhão', async () => {
  servidor({ entrar: emOrdem, abrir: semViagem, mural: [doMural], meus: meus() });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText('Piso conferido')).toBeTruthy();
  expect(await ouvir()).toMatch(/^4\.300 reais.*Goiânia.*para Rio Verde.*28 toneladas de Milho.*Coleta até 15 de janeiro/);
  await unmount();
  servidor({ entrar: emOrdem, abrir: semViagem, mural: [{ ...doMural, aceita_dividir: 1 }], meus: meus() });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Ver esta Carga');
  expect(screen.queryByText('Piso conferido')).toBeNull();
});

it('com a CNH fora de ordem, o formulário só vem aberto quando não há outra ação principal na tela', async () => {
  servidor({ entrar: semCnh, abrir: semViagem, mural: [doMural], meus: meus() });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Ver esta Carga');
  expect(screen.queryByRole('button', { name: 'Conferir a CNH' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'CNH' }));
  expect(screen.getByRole('button', { name: 'Conferir a CNH' })).toBeTruthy();
  await unmount();
  servidor({ entrar: semCnh, abrir: semViagem, mural: [], meus: meus() });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByRole('button', { name: 'Conferir a CNH' })).toBeTruthy();
});

it('sem Viagem, o Caminhoneiro vê a primeira Carga do Mural com o valor, e o que tem a receber', async () => {
  const conta = { situacao: 'Em execução', parcelas: [{ ...parcela, situacao: 'Recebido', valor: 1800 }, parcela] };
  const cancelada = { situacao: 'Cancelado', parcelas: [{ ...parcela, valor: 999 }] };
  servidor({ entrar: emOrdem, mural: [doMural, { ...doMural, name: 'C8', destino: 'Santos/SP' }], abrir: { agora: '2026-12-27 10:00:00', viagem: null }, meus: { fretes: [], a_receber: [conta, cancelada], a_pagar: [] } });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText('R$ 4.300,00')).toBeTruthy();
  expect(screen.getByText('Mais IBS e CBS, se houver')).toBeTruthy();
  expect(screen.getByText('28 t de Milho')).toBeTruthy();
  expect(screen.queryByText('Santos/SP')).toBeNull();
  expect(screen.getByText('A receber')).toBeTruthy();
  expect(screen.getByText(/^R\$\s4\.200,00$/)).toBeTruthy(); // sem a recebida e sem a do Frete cancelado
  expect(screen.getByText('Em 1 parcela. A primeira vence em 12/01/2099.')).toBeTruthy();
  for (const nome of ['Mural de Cargas', 'Pagamentos', 'Meus Fretes', 'Minha Viagem']) expect(screen.getAllByText(nome)).toHaveLength(1);
});

it('a Empresa vê primeiro o Frete que espera por ela, e a tela lê de novo ao voltar', async () => {
  servidor({ mural: [], entrar: { papel: 'Gestor', apto: true, validacoes: [] }, meus: { fretes: [fechado, { ...fechado, name: 'F2', situacao: 'Concluído', faltam: [] }], a_pagar: [], a_receber: [] } });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText('Precisa de você agora')).toBeTruthy();
  expect(titulos().slice(0, 2)).toEqual(['Frete', 'Precisa de você agora']);
  expect(screen.getAllByText('Goiânia/GO para Araguari/MG')).toHaveLength(1);
  expect(screen.getByText('Falta: CIOT.')).toBeTruthy();
  const lidas = () => chamadas.filter((c) => c.url.endsWith('cadastro.entrar')).length;
  const antes = lidas();
  await act(async () => router.push('/frete/mural'));
  await act(async () => router.back());
  await waitFor(() => expect(lidas()).toBeGreaterThan(antes));
});

it('com o Frete desligado, a entrada mostra só o aviso, sem link nem botão', async () => {
  servidor({ entrar: new Error(FECHADO) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText(FECHADO)).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
  expect(screen.queryByRole('button', { name: 'Tentar de novo' })).toBeNull();
});

it('quem só dirige ou só recebe, sem cadastro no Frete, chega à Viagem, aos Avisos, ao convite e às entregas', async () => {
  servidor({ entrar: new Error(SEM_PAPEL) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText(SEM_PAPEL)).toBeTruthy();
  const links = screen.getAllByRole('link').map((l) => l.props.href);
  expect(links).toEqual(['/frete/viagem', '/frete/avisos', '/frete/motorista', '/frete/entrega']);
  for (const nome of ['Minha Viagem', 'Avisos', 'Dirijo para outra pessoa ou Empresa', 'Entregas para receber']) expect(screen.getByText(nome)).toBeTruthy();
  respostas.entrar = emOrdem;
  await fireEvent.press(screen.getByRole('button', { name: 'Tentar de novo' }));
  expect(await screen.findByText('Seu cadastro está em ordem para o Frete.')).toBeTruthy();
});

it('no computador, quem o servidor recusa pode trocar de papel dali mesmo', async () => {
  mockLargura = 1280;
  const papeis = [{ chave: 'motorista', papel: 'Motorista', nao_lidos: 0 }, { chave: 'empresa:E1', papel: 'Gestor', nome: 'LIMA LTDA', nao_lidos: 0 }];
  servidor({ entrar: new Error(SEM_PAPEL), 'papel_ativo.meus': { ativo: 'motorista', papeis } });
  mudarPapel('motorista');
  try {
    await renderRouter('./src/app', { initialUrl: '/frete' });
    await screen.findByText(SEM_PAPEL);
    expect(await screen.findByText('Você está como Motorista')).toBeTruthy();
  } finally {
    await act(() => mudarPapel());
  }
});

const semViagem = { agora: '2026-12-27 10:00:00', viagem: null };
const meus = (mais = {}) => ({ fretes: [], a_receber: [], a_pagar: [], ...mais });

it('um erro do servidor ou a falta de sinal depois de aberta não apaga a tela nem a CNH que está sendo digitada', async () => {
  servidor({ entrar: semCnh, abrir: semViagem, mural: [], meus: meus({ fretes: [{ ...fechado, lado: 'Contratado' }] }) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await fireEvent.changeText(await screen.findByLabelText('Número de registro da CNH'), '0123');
  await screen.findByText('Precisa de você agora');
  const conferir = () => {
    expect(screen.getByLabelText('Número de registro da CNH').props.value).toBe('0123');
    expect(screen.getByText('Precisa de você agora')).toBeTruthy();
  };
  const boas = respostas;
  respostas = { ...boas, entrar: new Error('O servidor está fora do ar.') };
  await voltarOSinal();
  expect(await screen.findByText('O servidor está fora do ar.')).toBeTruthy();
  conferir();
  respostas = { ...boas, 'contratacao.meus': new Error('O servidor está fora do ar.') }; // só a lista não veio
  await voltarOSinal();
  await waitFor(() => expect(screen.queryByText('O servidor está fora do ar.')).toBeNull());
  conferir();
  comSinal = false;
  await voltarOSinal();
  expect(await screen.findByText('Sem conexão. Confira a internet e tente de novo.')).toBeTruthy();
  conferir();
});

it('desligado com a tela já aberta, sobra só o aviso', async () => {
  servidor({ entrar: emOrdem, abrir: semViagem, mural: [doMural], meus: meus() });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Ver esta Carga');
  respostas = { entrar: new Error(FECHADO) };
  await voltarOSinal();
  expect(await screen.findByText(FECHADO)).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
});

it('a leitura velha que chega depois não passa por cima da nova, nem o erro dela', async () => {
  const doMes = { ...parcela, valor: 100 };
  servidor({ entrar: emOrdem, abrir: semViagem, mural: [], meus: meus() });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Seu cadastro está em ordem para o Frete.');
  const boas = respostas;
  const [velhas, soltar] = [[] as Promise<unknown>[], [] as ((r: unknown) => void)[]];
  for (let i = 0; i < 3; i++) velhas.push(new Promise((pronto) => soltar.push(pronto)));
  respostas = { ...boas, entrar: velhas[0] };
  await voltarOSinal();
  respostas = { ...boas, entrar: velhas[1] };
  await voltarOSinal();
  respostas = { ...boas, 'pagamento.meus': velhas[2] };
  await voltarOSinal();
  respostas = { ...boas, meus: meus({ a_receber: [{ situacao: 'Concluído', parcelas: [parcela] }] }) };
  await voltarOSinal();
  await screen.findByText('Em 1 parcela. A primeira vence em 12/01/2099.');
  await act(async () => soltar[0](semCnh));
  await act(async () => soltar[1](new Error('O servidor está fora do ar.')));
  await act(async () => soltar[2](meus({ a_receber: [{ situacao: 'Concluído', parcelas: [doMes, doMes] }] })));
  expect(screen.getByText('Seu cadastro está em ordem para o Frete.')).toBeTruthy();
  expect(screen.queryByText('O servidor está fora do ar.')).toBeNull();
  expect(screen.getByText('Em 1 parcela. A primeira vence em 12/01/2099.')).toBeTruthy();
});

it('a Transportadora vê os dois lados: o que tem a receber e o que falta pagar, sem a parcela que ainda não tem conta', async () => {
  const semConta = { situacao: 'A pagar', valor: 0, vence_em: '2099-01-05 23:59:59' }; // rota/frete/pagamento.py, _final
  servidor({ entrar: { papel: 'Gestor', apto: true, validacoes: [] }, meus: meus({
    a_receber: [{ situacao: 'Concluído', parcelas: [parcela, semConta] }], a_pagar: [{ situacao: 'Concluído', parcelas: [semConta, { ...parcela, valor: 1500 }, { ...parcela, situacao: 'Não recebido', valor: 700, vence_em: '2099-01-10 23:59:59' }] }],
  }) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('A receber');
  naOrdem('A receber', /^R\$\s4\.200,00$/, 'Em 1 parcela. A primeira vence em 12/01/2099.', 'Falta pagar', /^R\$\s2\.200,00$/, 'Em 2 parcelas. A primeira vence em 10/01/2099.');
  expect(screen.getByRole('link', { name: 'Pagamentos a receber' })).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Pagamentos a fazer' })).toBeTruthy();
});

it('só com parcela sem valor, não há placa de dinheiro', async () => {
  servidor({ entrar: { papel: 'Gestor', apto: true, validacoes: [] }, meus: meus({ a_pagar: [{ situacao: 'Concluído', parcelas: [{ situacao: 'A pagar', valor: 0, vence_em: null }] }] }) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Seu cadastro está em ordem para o Frete.');
  expect(screen.queryByText('Falta pagar')).toBeNull();
});

it('a Empresa lê que a parcela vence hoje', async () => {
  const d = new Date();
  const hoje = [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-');
  servidor({ entrar: { papel: 'Gestor', apto: true, validacoes: [] }, meus: meus({ a_pagar: [{ situacao: 'Concluído', parcelas: [parcela, { ...parcela, vence_em: `${hoje} 23:59:59` }] }] }) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText('Em 2 parcelas. A primeira vence hoje.')).toBeTruthy();
  expect(screen.getByText('Falta pagar')).toBeTruthy();
});

it('no celular o dinheiro vem logo depois da primeira placa e antes dos links; no computador, na coluna do lado', async () => {
  const conta = { situacao: 'Concluído', parcelas: [parcela] };
  const daqui = { entrar: emOrdem, abrir: semViagem, mural: [doMural], meus: meus({ a_receber: [conta] }) };
  servidor(daqui);
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('A receber');
  naOrdem('Ver esta Carga', 'A receber', 'Pagamentos', 'Meus Fretes', 'Seu cadastro');
  await unmount();
  mockLargura = 1280;
  servidor(daqui);
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('A receber');
  expect(titulos().filter((t) => ['A receber', 'Seu cadastro'].includes(t))).toEqual(['A receber', 'Seu cadastro']);
  naOrdem('Ver esta Carga', 'A receber', 'Seu cadastro');
  expect(textos().lastIndexOf('Meus Fretes')).toBeLessThan(textos().indexOf('A receber'));
});

// Formato de rota.frete.viagem.abrir (rota/frete/test_viagem.py). Valores FICTÍCIOS.
const umaParada = (ordem: number, tipo: string, municipio: string, uf: string, mais = {}) => ({
  parada: `P${ordem}`, ordem, tipo, situacao: 'Pendente', cep: '74000000', endereco: 'Rua Fictícia, 10', latitude: -16.68, longitude: -49.26, municipio, uf,
  janela_inicio: '2099-01-10 08:00:00', janela_fim: '2099-01-10 18:00:00', chegada: null, saida: null, ...mais,
});
const naEstrada = (mais = {}) => ({
  agora: '2026-12-27 10:00:00', viagem: {
    name: 'V1', frete: 'F1', carga: 'C1', situacao: 'Atribuída', rota: 'Goiânia/GO para São Paulo/SP', faltam: [], dirijo: true, contratante_nome: 'LIMA FICTICIA', contratado: { nome: 'JOAO FICTICIO' },
    placas: 'ABC1D23', paradas: [umaParada(1, 'Coleta', 'Goiânia', 'GO'), umaParada(2, 'Entrega', 'São Paulo', 'SP')], ...mais,
  },
});
const emTransito = (mais = {}) => naEstrada({ situacao: 'Em trânsito', paradas: [umaParada(1, 'Coleta', 'Goiânia', 'GO', { situacao: 'Concluída' }), umaParada(2, 'Entrega', 'São Paulo', 'SP')], ...mais });
const ouvir = async () => {
  await fireEvent.press(screen.getByRole('button', { name: 'Ouvir esta placa' }));
  await waitFor(() => expect(mockVoz.speak).toHaveBeenCalled());
  return mockVoz.speak.mock.lastCall![0];
};

it('com a Viagem aberta, a primeira placa diz a próxima Parada, o prazo e o que segura o caminhão', async () => {
  servidor({ entrar: emOrdem, abrir: naEstrada({ faltam: ['CIOT'] }), mural: [doMural], meus: meus({ fretes: [{ ...fechado, lado: 'Contratado' }] }) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  const segura = 'Falta o CIOT deste Frete. Sem ele o caminhão não sai para a coleta.';
  expect(await screen.findByText(segura)).toBeTruthy();
  naOrdem('Coleta em Goiânia/GO', 'Chegue até 10/01/2099 18:00.', segura, 'Minha Viagem', 'Meus Fretes');
  expect(screen.queryByText('Precisa de você agora')).toBeNull(); // o Frete desta Viagem já está na placa dela
  expect(screen.queryByText('Ver esta Carga')).toBeNull();
  expect(await ouvir()).toMatch(/^Coleta em Goiânia.*Chegue até.*Falta o .*caminhão não sai para a coleta\.$/);
});

it('sem sinal na abertura, a Viagem vem da cópia do aparelho, com os links que não pedem o cadastro', async () => {
  servidor({ entrar: emOrdem, abrir: naEstrada() });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Coleta em Goiânia/GO');
  await unmount();
  comSinal = false;
  await renderRouter('./src/app', { initialUrl: '/frete' });
  expect(await screen.findByText('Coleta em Goiânia/GO')).toBeTruthy();
  expect(screen.getByText('Sem conexão. Confira a internet e tente de novo.')).toBeTruthy();
  expect(screen.getByText('Chegue até 10/01/2099 18:00.')).toBeTruthy();
  expect(screen.getAllByText('Minha Viagem')).toHaveLength(1);
  expect(screen.getByText('Dirijo para outra pessoa ou Empresa')).toBeTruthy();
});

it('sem sinal, a cópia da Viagem do Caminhoneiro não aparece para quem está como Gestor', async () => {
  servidor({ entrar: emOrdem, abrir: naEstrada() });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Coleta em Goiânia/GO');
  await unmount();
  servidor({ entrar: { papel: 'Gestor', apto: true, validacoes: [] }, meus: meus() });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Minhas Cargas');
  comSinal = false;
  await voltarOSinal();
  await screen.findByText('Sem conexão. Confira a internet e tente de novo.');
  expect(screen.queryByText('Coleta em Goiânia/GO')).toBeNull();
});

it('a Viagem parada por uma Ocorrência diz isso, na placa e no Ouvir, e não manda chegar', async () => {
  servidor({ entrar: emOrdem, abrir: emTransito({ situacao: 'Interrompida' }) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  const parou = 'A Viagem está parada por uma Ocorrência. Abra a Ocorrência para dizer que o caminhão seguiu ou para ver o que a Empresa escolheu.';
  expect(await screen.findByText(parou)).toBeTruthy();
  expect(screen.queryByText(/Chegue até/)).toBeNull();
  const fala = await ouvir();
  expect(fala).toContain(parou);
  expect(fala).not.toMatch(/até/i);
});

it('cada pedido leva à tela em que se resolve', async () => {
  const pedidos = [{ ...fechado, name: 'F1', lado: 'Contratado', faltam: [], viagem: 'A atribuir' }, { ...fechado, name: 'F2', situacao: 'Cancelamento pendente' }, { ...fechado, name: 'F3', situacao: 'Cancelado', a_cancelar: [{ numero: '1' }] }];
  servidor({ entrar: { papel: 'Gestor', apto: true, validacoes: [] }, meus: meus({ fretes: pedidos }) });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Escolha quem dirige.');
  const destinos = screen.getAllByRole('link').map((l) => l.props.href);
  expect(screen.getByRole('link', { name: 'Atribuir Frete' })).toBeTruthy(); // no celular não há o menu do lado
  expect(destinos.slice(1, 4)).toEqual(['/frete/atribuir?f=F1', '/frete/cancelar?f=F2', '/frete/fretes']);
});

/** O navegador com a permissão dada (ou não): devolve como mandar uma posição. */
function gps(state: 'granted' | 'prompt') {
  let ver: ((p: unknown) => void) | undefined;
  const geo = { getCurrentPosition: jest.fn(), watchPosition: jest.fn((f: typeof ver) => ((ver = f), 1)), clearWatch: jest.fn(() => (ver = undefined)) };
  Object.defineProperty(globalThis.navigator, 'geolocation', { value: geo, configurable: true });
  Object.defineProperty(globalThis.navigator, 'permissions', { value: { query: async () => ({ state }) }, configurable: true });
  return { geo, mover: (latitude: number, speed: number) => act(async () => ver?.({ coords: { latitude, longitude: -49.26, accuracy: 10, speed } })) };
}
afterEach(() => void gps('prompt'));

it.each([['Em trânsito', emTransito(), 'Entrega em São Paulo/SP'], ['A caminho da coleta', naEstrada({ situacao: 'A caminho da coleta' }), 'Coleta em Goiânia/GO']])(
  '%s com o caminhão andando, fica só a placa da próxima Parada com o Ouvir; parado, volta tudo', async (_situacao, abrir, parada) => {
    const { mover } = gps('granted');
    servidor({ entrar: semCnh, abrir, meus: meus({ fretes: [{ ...fechado, name: 'F2', lado: 'Contratado' }], a_receber: [{ situacao: 'Concluído', parcelas: [parcela] }] }) });
    await renderRouter('./src/app', { initialUrl: '/frete' });
    await screen.findByText(parada);
    await fireEvent.press(screen.getByRole('button', { name: 'CNH' }));
    await fireEvent.changeText(screen.getByLabelText('Número de registro da CNH'), '0123');
    await mover(-16.78, 20); // 72 km/h, a 11 km da Parada
    expect(textos()).toEqual([parada, 'Ouvir', 'Chegue até 10/01/2099 18:00.', 'Faltam 11 km em linha reta.']);
    expect(screen.queryAllByRole('link')).toEqual([]);
    expect(screen.getAllByRole('button')).toHaveLength(1);
    expect(await ouvir()).toMatch(/^(Entrega em São Paulo|Coleta em Goiânia).*Chegue até 10 de janeiro.*Faltam 11 quilômetros em linha reta\.$/);
    const caladas = mockVoz.stop.mock.calls.length;
    await mover(-16.6805, 0); // parou perto dali: a voz só para se o texto mudar
    expect(screen.getByText('Falta menos de 2 km em linha reta.')).toBeTruthy();
    await mover(-16.6806, 20);
    expect(mockVoz.stop.mock.calls.length).toBe(caladas + 1);
    await mover(-16.6806, 0);
    expect(screen.getByRole('link', { name: 'Minha Viagem' })).toBeTruthy();
    expect(screen.getByText('A receber')).toBeTruthy();
    expect(screen.getByLabelText('Número de registro da CNH').props.value).toBe('0123');
  },
);

it('o Início não pede a localização: sem a permissão, nada é lido', async () => {
  const { geo } = gps('prompt');
  servidor({ entrar: emOrdem, abrir: emTransito() });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Entrega em São Paulo/SP');
  expect(geo.watchPosition).not.toHaveBeenCalled();
  expect(geo.getCurrentPosition).not.toHaveBeenCalled();
});

it('na coleta e sem Viagem, o Início não segue a posição, e para de seguir ao sair da tela', async () => {
  const { geo } = gps('granted');
  servidor({ entrar: emOrdem, abrir: naEstrada({ situacao: 'Na coleta' }) });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Coleta em Goiânia/GO');
  expect(geo.watchPosition).not.toHaveBeenCalled();
  await unmount();
  servidor({ entrar: emOrdem, abrir: emTransito(), mural: [] });
  await renderRouter('./src/app', { initialUrl: '/frete' });
  await screen.findByText('Entrega em São Paulo/SP');
  await waitFor(() => expect(geo.watchPosition).toHaveBeenCalledTimes(1));
  await act(async () => router.push('/frete/mural'));
  expect(geo.clearWatch).toHaveBeenCalledTimes(1);
});
