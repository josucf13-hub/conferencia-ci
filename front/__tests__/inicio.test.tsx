import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

import { botoes } from '../src/pecas';
import { guardar } from '../src/rascunho-guardado';

jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>) => void lista.set(id, corpo),
    listar: async () => [...lista].map(([id, corpo]) => ({ id, corpo })),
    remover: async (id: string) => void lista.delete(id),
    assumirAparelho: async () => false,
  };
});

// Formato de rota.emissor.prontidao.posso_emitir (rota/emissor/test_prontidao.py) e empresa.minha.
function servidor(respostas: Record<string, unknown>) {
  globalThis.fetch = jest.fn(async (url: string) => {
    const chave = Object.keys(respostas).find((k) => String(url).includes(k));
    return { ok: true, json: async () => ({ message: chave ? respostas[chave] : [] }) };
  }) as unknown as typeof fetch;
}
jest.mock('../src/aparelho', () => ({ ...jest.requireActual('../src/aparelho'), chavePublica: async () => 'CHAVE-PUBLICA-DESTE-APARELHO' }));
jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'danfe.jpg', uri: 'blob:x', mimeType: 'image/jpeg', file: { type: 'image/jpeg', size: 4 } }] }),
}));

it('Tirar foto da DANFE abre a câmera no Início, e Criar nota já abre lendo a foto', async () => {
  servidor({
    posso_emitir: { pode: true, falta: [], caminho: 'Certificado próprio', emitente: 'E1', certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null }, meu_plano: { mostrar: false }, 'notas.listar': { notas: [] },
    pedir_envio: { foto: 'F1', url: 'https://envio.test/x', metodo: 'PUT', cabecalhos: {} },
    'ocr.ler': { foto: 'F1', situacao: 'Lida', chave: '1'.repeat(44), remetente: { nome: 'ARMAZEM FICTICIO' }, conferencia: { chave: '1'.repeat(44), erro: null } },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  const foto = await screen.findByRole('button', { name: 'Tirar foto da DANFE' });
  expect(foto).toHaveStyle({ backgroundColor: botoes.botaoViva.backgroundColor }); // na placa da marca, o acento: sem ele, some no escuro
  expect(within(foto).getByText('Tirar foto da DANFE')).toHaveStyle({ color: botoes.textoViva.color });
  await fireEvent.press(foto);
  expect(await screen.findByText('Lido da DANFE')).toBeTruthy();
  expect(screen.getByText('ARMAZEM FICTICIO')).toBeTruthy();
});

const semCertificado = {
  posso_emitir: { pode: false, falta: ['certificado', 'rntrc', 'caminhao'], caminho: 'Certificado próprio', emitente: null, certificado: null, liberacao: null, aparelho: null },
  'empresa.minha': { empresa: null },
  meu_plano: { mostrar: false },
};

it('repete a última Nota emitida a um toque do Início', async () => {
  const linha = (name: string, situacao: string, destino_municipio: string) => ({ name, situacao, origem_municipio: 'Goiânia', destino_municipio, criada: '2026-12-30 08:00:00', documentos: [] });
  servidor({
    posso_emitir: { pode: true, falta: [], caminho: 'Certificado próprio', emitente: 'E1', certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null }, meu_plano: { mostrar: false },
    'notas.listar': { notas: [linha('N3', 'Rejeitada', 'Belo Horizonte'), linha('N2', 'Encerrada', 'Uberlândia')] },
    'emissao.copiar': 'N4',
    'emissao.ler': { name: 'N4', situacao: 'Rascunho', pendencias: [], documentos: [], participantes: [], nfes: [] },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Criar outra igual à última' }));
  expect(await screen.findByRole('heading', { name: 'Confira a sua Nota' })).toBeTruthy();
  const pedido = (globalThis.fetch as jest.Mock).mock.calls.find(([url]) => String(url).includes('emissao.copiar'));
  expect(JSON.parse(pedido[1].body)).toEqual({ nota: 'N2' }); // a emitida, não a recusada
});

it('no celular, a Nota que ficou sem o MDF-e aparece no Início, mesmo fora das três últimas', async () => {
  const linha = (name: string, situacao: string) => ({ name, situacao, origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia', criada: '2026-12-30 08:00:00', documentos: [] });
  servidor({
    posso_emitir: { pode: true, falta: [], caminho: 'Certificado próprio', emitente: 'E1', certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null }, meu_plano: { mostrar: false },
    'notas.listar': { notas: [linha('N5', 'Encerrada'), linha('N4', 'Encerrada'), linha('N3', 'Encerrada'), linha('N2', 'Só CT-e autorizado')] },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  const aviso = await screen.findByRole('link', { name: /Uma Nota está sem/ });
  expect(aviso).toHaveTextContent(/Não saia com a carga/);
  await fireEvent.press(aviso);
  expect(screen).toHaveSearchParams({ nome: 'N2' });
});

it('na primeira vez, o Início mostra só o caminho até a primeira Nota e leva a quem ainda não tem certificado', async () => {
  servidor(semCertificado);
  await renderRouter('./src/app', { initialUrl: '/inicio' });

  expect(await screen.findByText('Até a primeira Nota')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Entender a Nota' })).toBeTruthy();
  expect(screen.getByRole('link', { name: /Ajuda e chamados/ })).toBeTruthy();
  expect(screen.queryByText('Últimas Notas')).toBeNull();
  expect(screen.queryByText('O que você precisa para emitir')).toBeNull();

  await fireEvent.press(screen.getByRole('link', { name: 'Ainda não tenho certificado' }));
  expect(await screen.findByRole('heading', { name: 'Como conseguir o certificado' })).toBeTruthy();
});

it('quem não tem CNPJ sai do certificado para o Só tenho CPF, e o Início deixa de pedir o certificado', async () => {
  const caminhos = [{ caminho: 'Certificado próprio', titulo: 'Tenho CNPJ', explicacao: '' }, { caminho: 'CNTA', titulo: 'Só tenho CPF', explicacao: '', aberto: false }];
  const respostas: Record<string, unknown> = { ...semCertificado, 'cadastro.caminhos': caminhos, meu_cadastro: { caminhoneiro: null, veiculos: [], apolice: null, cnta_ativa: false }, meu_certificado: { emitente: null, certificado: null }, 'nucleo.parceiro': { parceiros: [] } };
  servidor(respostas);
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  expect(await screen.findByRole('link', { name: 'Não tenho CNPJ' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('link', { name: 'Ainda não tenho certificado' }));
  await fireEvent.press(await screen.findByRole('link', { name: /^Não tenho CNPJ/ }));
  expect(await screen.findByRole('radio', { name: 'Só tenho CPF', checked: true })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Salvar cadastro' })).toBeTruthy();

  servidor({ ...respostas, posso_emitir: { ...(semCertificado.posso_emitir as object), caminho: 'CNTA' } }); // o que o servidor diz depois de salvar
  await act(async () => router.navigate('/inicio'));
  await waitFor(() => expect(screen.queryByText('Falta o certificado para a primeira Nota')).toBeNull());
});

it('com a mensalidade vencida, a linha Plano diz que está atrasado e desde quando, e cada linha tem a sua divisória', async () => {
  servidor({
    ...semCertificado,
    posso_emitir: { pode: false, falta: ['plano'], caminho: 'Certificado próprio', emitente: null, certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    meu_plano: { mostrar: true, ligada: true, situacao: 'Assinada', bloqueio: null, atrasado_desde: '2026-12-15' },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });

  expect(await screen.findByText('Plano atrasado')).toBeTruthy();
  expect(screen.getByText(/Venceu em 15\/12\/2026/)).toBeTruthy();
  expect(screen.queryByText('Assinado')).toBeNull();
  // Cada linha é um item da lista: Ajuda não vai junto com o Plano.
  let item = screen.getByText('Plano atrasado');
  while (item.props.role !== 'listitem') item = item.parent!;
  expect(within(item).queryByText('Ajuda e chamados')).toBeNull();
});

it('sem sinal, o Início não diz que falta o certificado: não sabe nem se a pessoa usa um', async () => {
  globalThis.fetch = jest.fn(async () => { throw new TypeError('Failed to fetch'); }) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/inicio' });

  expect(await screen.findByText(/^Sem sinal\. A Nota que você preencher fica guardada/)).toBeTruthy();
  expect(screen.queryByText(/Sem conexão/)).toBeNull();
  // O que precisa de rede não é oferecido, e a Ajuda não fica debaixo de um título que promete outra coisa.
  expect(screen.queryByText('Tirar foto da DANFE')).toBeNull();
  expect(screen.queryByText('O que você precisa para emitir')).toBeNull();
  expect(screen.getByText('Ajuda e chamados')).toBeTruthy();
  expect(screen.getByText('Preencher e guardar rascunho')).toBeTruthy();
  expect(screen.queryByText('Ainda não enviado')).toBeNull();
  await fireEvent.press(screen.getByRole('link', { name: 'Preencher à mão' }));
  expect(await screen.findByLabelText('Cidade de origem')).toBeTruthy();
  expect(screen.queryByText('Tirar foto da DANFE')).toBeNull();
});

it('o caminhoneiro com cadastro próprio vê no Início o convite para dirigir, não o de equipe, e as viagens pela frota', async () => {
  servidor({
    posso_emitir: { pode: true, falta: [], caminho: 'Certificado próprio', viagens: true, emitente: 'E1', certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null, convites: [{ name: 'M1', empresa: 'FROTA FICTICIA', papel: 'Motorista' }, { name: 'M2', empresa: 'OUTRA FICTICIA', papel: 'Operador' }] },
    meu_plano: { mostrar: false }, 'notas.listar': { notas: [] }, meu_aparelho: { pin: false },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  expect(await screen.findByRole('button', { name: 'Aceitar o convite da FROTA FICTICIA' })).toBeTruthy();
  expect(screen.queryByText(/OUTRA FICTICIA/)).toBeNull(); // ele não entra em equipe
  expect(screen.getByRole('link', { name: /^Viagens pela frota/ })).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Notas' })).toBeTruthy(); // o menu continua o dele, não o de quem só dirige
});

it.each([[true, 0], [false, 1]])('quem entrou sem certificado (convite para dirigir: %s) vê o pedido do certificado %s vez', async (convidado, vezes) => {
  servidor({
    posso_emitir: { pode: false, falta: [], caminho: null, emitente: null, certificado: null, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null, convites: convidado ? [{ name: 'M1', empresa: 'FROTA FICTICIA', papel: 'Motorista', pede_codigo: false }] : [] },
    meu_plano: { mostrar: false }, 'notas.listar': { notas: [] }, meu_aparelho: { pin: false },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  if (convidado) expect(await screen.findByRole('button', { name: 'Aceitar o convite da FROTA FICTICIA' })).toBeTruthy();
  else expect(await screen.findByText(/Falta o certificado/)).toBeTruthy();
  expect(screen.queryAllByText(/Falta o certificado/)).toHaveLength(vezes);
});

it('no celular, a Nota recusada e a que espera o MDF-e da transportadora aparecem no Início, como no computador', async () => {
  const linha = (name: string, situacao: string, mais = {}) => ({ name, situacao, origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia', criada: '2026-12-30 08:00:00', documentos: [], ...mais });
  servidor({
    posso_emitir: { pode: true, falta: [], caminho: 'Certificado próprio', emitente: 'E1', certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null }, meu_plano: { mostrar: false },
    'notas.listar': { notas: [linha('N5', 'Encerrada'), linha('N4', 'Encerrada'), linha('N3', 'Encerrada'), linha('N2', 'Rejeitada'), linha('N1', 'Só CT-e autorizado', { mdfe_dela: 'falta' })] },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  expect(await screen.findByRole('link', { name: /A SEFAZ recusou uma Nota/ })).toBeTruthy();
  expect(screen.getByRole('link', { name: /Guarde o MDF.*transportadora/ })).toBeTruthy();
  expect(screen.queryByRole('link', { name: /sem o MDF/ })).toBeNull();
});

// "Frete ligado" (#92): quem está na estrada abre a Viagem da cópia do aparelho, sem sinal ou com o plano parado.
describe('com o Frete ligado', () => {
  beforeEach(() => void ((globalThis as { rota?: unknown }).rota = { frete: true }));
  afterEach(() => void delete (globalThis as { rota?: unknown }).rota);

  it('sem sinal a entrada do Frete fica, e o que é da Viagem não vira rascunho de Nota', async () => {
    await guardar('viagem', { copia: 1, viagem: { name: 'V1' } });
    await guardar('chegada-1', { metodo: 'rota.frete.viagem.registrar', corpo: { viagem: 'V1' }, registro: { relogio: 1, corrido: 1, execucao: 'x' } });
    await guardar('nota-1', { origem_municipio: 'Goiânia', destino_municipio: 'Uberlândia' });
    globalThis.fetch = jest.fn(async () => { throw new TypeError('Failed to fetch'); }) as unknown as typeof fetch;
    await renderRouter('./src/app', { initialUrl: '/inicio' });
    expect(await screen.findByText(/^1 rascunho neste aparelho/)).toBeTruthy();
    expect(screen.getByText('Abrir o Frete')).toBeTruthy();
  });

  it('com o plano parado, a entrada do Frete fica', async () => {
    servidor({ ...semCertificado, meu_plano: { mostrar: true, situacao: 'Assinada', bloqueio: 'O pagamento do plano está atrasado desde 15/12/2026.' } });
    await renderRouter('./src/app', { initialUrl: '/inicio' });
    expect(await screen.findByText('Pague a mensalidade para criar Nota nova')).toBeTruthy();
    expect(screen.getByText('Abrir o Frete')).toBeTruthy();
  });
});

it('quem aceita o convite da equipe no Início vê que entrou', async () => {
  servidor({
    posso_emitir: { pode: false, falta: [], caminho: null, emitente: null, certificado: null, liberacao: null, aparelho: null },
    'empresa.minha': { empresa: null, convites: [{ name: 'M1', empresa: 'FROTA FICTICIA', papel: 'Operador', pede_codigo: false }] },
    'empresa.aceitar': {}, meu_plano: { mostrar: false }, 'notas.listar': { notas: [] }, meu_aparelho: { pin: false },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Aceitar o convite da FROTA FICTICIA' }));
  expect(await screen.findByText('Você entrou na equipe.')).toBeTruthy();
});

it.each([[true, 1], [false, 0]])('a empresa que ainda não emite CT-e fica sabendo no Início, antes de preencher (%s)', async (sem_icms, vezes) => {
  servidor({
    posso_emitir: { pode: true, falta: [], sem_icms, da_empresa: true, caminho: null, certificado: { situacao: 'Ativo', validade: '2027-12-01', em_dia: true }, aparelho: null },
    'empresa.minha': { empresa: null }, meu_plano: { mostrar: false }, 'notas.listar': { notas: [] },
  });
  await renderRouter('./src/app', { initialUrl: '/inicio' });
  await screen.findByRole('button', { name: 'Tirar foto da DANFE' });
  expect(screen.queryAllByText('O app ainda não emite CT-e para a sua empresa')).toHaveLength(vezes);
});
