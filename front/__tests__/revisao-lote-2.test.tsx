// Os defeitos que a revisão do lote 2 achou nas telas do Frete (#127), um teste para cada um.
import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

let mockLargura = 390;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({ __esModule: true, default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }) }));
const janela = new EventTarget();
Object.assign(globalThis, { addEventListener: janela.addEventListener.bind(janela), removeEventListener: janela.removeEventListener.bind(janela) });
let respostas: Record<string, any> = {};
const chamadas: { metodo: string; corpo?: any }[] = [];
beforeEach(() => {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').slice(-2).join('.');
    const corpo = init?.body ? JSON.parse(init.body) : undefined;
    chamadas.push({ metodo, corpo });
    const r = respostas[metodo];
    const lido = typeof r === 'function' ? r(corpo) : r;
    if (lido instanceof Error) return { ok: false, json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: lido.message })]) }) };
    return { json: async () => ({ message: lido ?? {} }) };
  }) as unknown as typeof fetch;
});
const abrir = async (r: Record<string, any>, url: string) => { respostas = r; await renderRouter('./src/app', { initialUrl: url }); };

const v = { name: 'VIAGEM-1', frete: 'F1', situacao: 'Aguardando Motorista', responder_ate: '2026-12-30 10:00:00', rota: 'Goiânia/GO para São Paulo/SP', placas: 'TST2B22', dono: 'ZE',
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', entrega_inicio: '2027-01-01 08:00:00', entrega_fim: '2027-01-01 18:00:00', distancia_km: 780, empregado: false };
const minhas = { viagens: [v], recusas: [], dias_da_recusa: 7, cnh: { situacao: 'Em ordem', texto: '' }, dirijo_para: [{ name: 'M1', dono: 'ZE', empregado: false }] };
it('a agenda barrou o aceite: a tela não diz que a Viagem foi aceita', async () => {
  await abrir({ 'atribuicao.minhas': minhas, 'atribuicao.responder': { ...minhas, agenda: { viagem: 'VIAGEM-1', motivo: 'Não cabe na agenda.', revisao: null } } }, '/frete/motorista');
  await fireEvent.press(await screen.findByRole('button', { name: 'Aceitar a Viagem' }));
  expect(await screen.findByText('Não cabe na agenda.')).toBeTruthy();
  expect(screen.queryByText(/Viagem aceita/)).toBeNull();
});

const falta = { frete: 'F1', lado: 'Contratante', rota: 'A/GO para B/SP', outro_lado: 'LIMA', criterios: { a: 'Pagamento', b: 'Espera' }, ate: '2027-01-26 23:59:59' };
const outra = { ...falta, frete: 'F2', outro_lado: 'COSTA' };
it('enviar a primeira avaliação não apaga as notas da segunda', async () => {
  const t = { reputacoes: [], a_avaliar: [falta, outra], recebidas: [], culpas: [] };
  await abrir({ 'avaliacao.minha': t, 'avaliacao.avaliar': { ...t, a_avaliar: [outra] } }, '/frete/reputacao');
  const costa = within(await screen.findByLabelText(/^Avaliar COSTA/));
  await fireEvent.press(costa.getByLabelText('Pagamento: 4'));
  const lima = within(screen.getByLabelText(/^Avaliar LIMA/));
  await fireEvent.press(lima.getByLabelText('Pagamento: 5'));
  await fireEvent.press(lima.getByLabelText('Espera: 5'));
  await fireEvent.press(lima.getByText('Enviar avaliação'));
  await waitFor(() => expect(screen.queryByLabelText(/^Avaliar LIMA/)).toBeNull());
  expect(screen.getByLabelText('Pagamento: 4').props['aria-checked'] ?? screen.getByLabelText('Pagamento: 4').props.accessibilityState?.checked).toBe(true);
});

const nada = { caminhoneiros: null, empresas: null, cargas: null, fretes: null };
const m = (name: string, nome: string, situacao: string) => ({ name, nome, cpf: '***', caminho: 'Certificado próprio', situacao, desde: '2026-12-20 10:00:00' });
const painel = { entidade: 'Entidade A', raiz: true, cnta: false, link: 'x', percentual: 4, teto: 10, recebe: true, cria_abaixo: true, rede: [], empresas: [], motivos: ['Uso indevido'],
  indicadores: { mes: '11/2026', minimo: 5, entidade: nada, abaixo: null } };
it('aprovar uma pessoa não apaga o texto da suspensão de outra', async () => {
  await abrir({ 'entidade.minhas': { convites: [], entidades: ['Entidade A'] }, 'entidade.painel': { ...painel, membros: [m('p', 'ANA', ''), m('z', 'ZECA', 'Aprovado')] },
    'entidade.responder': { ...painel, membros: [m('p', 'ANA', 'Aprovado'), m('z', 'ZECA', 'Aprovado')] } }, '/entidade');
  await fireEvent.press(await screen.findByRole('button', { name: 'Suspender ZECA' }));
  await fireEvent.changeText(screen.getByLabelText('O que aconteceu (a pessoa lê este texto)'), 'Texto longo');
  await fireEvent.press(screen.getByRole('button', { name: 'Aprovar ANA' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Aprovar ANA' })).toBeNull());
  expect(screen.getByLabelText('O que aconteceu (a pessoa lê este texto)').props.value).toBe('Texto longo');
});

const viagem = { name: 'VIAGEM-1', frete: 'F1', carga: 'C1', situacao: 'A atribuir', rota: v.rota, faltam: [], paradas: [], atribuo: true, contratado: { nome: 'X' }, contratante_nome: 'E' };
const frete = { name: 'F1', carga: 'C1', situacao: 'Contratado', viagem: 'A atribuir', lado: 'Contratado', rota: v.rota, coleta_inicio: v.coleta_inicio, coleta_fim: v.coleta_fim, valor: 100, placas: 'AAA', contratante_nome: 'E', faltam: [], a_encerrar: [], a_cancelar: [] };
const op = { situacao: 'A atribuir', pode_mudar: true, eu_dirijo: false, atual: null, motorista: null, placas: 'TST2B22', veiculo: 'V2', reboques: ['R1'],
  motoristas: [{ name: 'M1', nome: 'JOSE', situacao: 'Ativo' }], veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23' }, { name: 'V2', tipo: 'Tração', placa: 'TST2B22' }, { name: 'R1', tipo: 'Reboque', placa: 'RRR' }] };
it('na volta, o caminhão trocado em outra tela vale: mandar o antigo desfaria a troca', async () => {
  let atual: any = op;
  await abrir({ 'contratacao.meus': { fretes: [frete], candidaturas: [] }, 'viagem.abrir': { viagem }, 'atribuicao.opcoes': () => atual, 'atribuicao.atribuir': () => atual, 'motorista.da_frota': { motoristas: [], empresa: true } }, '/frete/atribuir?f=F1');
  await screen.findByRole('radio', { name: 'JOSE' });
  await act(async () => router.push('/frete/motoristas'));
  atual = { ...op, veiculo: 'V1', reboques: [], placas: 'ABC1D23' };
  const n = chamadas.filter((c) => c.metodo === 'atribuicao.opcoes').length;
  await act(async () => router.back());
  await waitFor(() => expect(chamadas.filter((c) => c.metodo === 'atribuicao.opcoes').length).toBeGreaterThan(n));
  await fireEvent.press(await screen.findByRole('radio', { name: 'JOSE' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Mandar para JOSE' }));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'atribuicao.atribuir')?.corpo).toMatchObject({ veiculo: 'V1', reboques: [] }));
});

const mot = (name: string, nome: string, situacao: string) => ({ name, nome, cpf: '1', empregado: 0, situacao, convite_vencido: false });
it('o erro do convite de uma pessoa aparece na linha dela, e não no cadastro de outra', async () => {
  await abrir({ 'motorista.da_frota': { motoristas: [mot('a', 'JOAO', 'Ativo'), mot('b', 'MARIA', 'Sem convite')], empresa: true }, 'motorista.convidar': new Error('Falta o e-mail de MARIA.') }, '/frete/motoristas');
  await fireEvent.press(await screen.findByRole('button', { name: 'Mudar JOAO' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Convidar MARIA' }));
  await screen.findByText('Falta o e-mail de MARIA.');
  expect(within(screen.getByLabelText('JOAO')).queryByText('Falta o e-mail de MARIA.')).toBeNull();
  expect(within(screen.getByLabelText('MARIA')).getByText('Falta o e-mail de MARIA.')).toBeTruthy();
});

it('a segunda recusa do empregado aparece aberta', async () => {
  const r = (n: string, motivo: string) => ({ name: n, motivo, quando: '2026-12-27 10:00:00', rota: v.rota });
  const emp = { ...minhas, viagens: [{ ...v, empregado: true }], recusas: [r('R1', 'Descanso')] };
  await abrir({ 'atribuicao.minhas': emp, 'atribuicao.responder': { ...emp, viagens: [], recusas: [r('R2', 'Documento'), r('R1', 'Descanso')] } }, '/frete/motorista');
  await fireEvent.press(await screen.findByRole('button', { name: 'Não posso ir' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Documento' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Enviar a resposta' }));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Enviar a resposta' })).toBeNull());
  expect(screen.queryByText(/Motivo: Documento/)).toBeTruthy();
});
it('Caminhoneiro com dois caminhões e sem motorista: a tela diz que é ele quem dirige', async () => {
  await abrir({ 'contratacao.meus': { fretes: [{ ...frete, viagem: 'Atribuída' }], candidaturas: [] }, 'viagem.abrir': { viagem: { ...viagem, situacao: 'Atribuída' } },
    'atribuicao.opcoes': { ...op, situacao: 'Atribuída', eu_dirijo: true, atual: 'ZE', motoristas: [] } }, '/frete/atribuir?f=F1');
  await screen.findByText('Abrir a Viagem', {}, { timeout: 20000 });
  await waitFor(() => expect(chamadas.some((c) => c.metodo === 'atribuicao.opcoes')).toBe(true));
  await act(async () => { await Promise.resolve(); });
  expect(await screen.findByText('Você dirige, com TST2B22.')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Cadastrar um motorista' })).toBeTruthy();
});
it('girar o tablet não apaga a escolha', async () => {
  mockLargura = 1024;
  const r = { 'contratacao.meus': { fretes: [frete], candidaturas: [] }, 'viagem.abrir': { viagem }, 'atribuicao.opcoes': op };
  await abrir(r, '/frete/atribuir?f=F1');
  await fireEvent.press(await screen.findByRole('radio', { name: 'JOSE' }, { timeout: 15000 }));
  await screen.findByRole('button', { name: 'Mandar para JOSE' });
  mockLargura = 768;
  await act(async () => router.setParams({ x: '1' }));
  await act(async () => { await Promise.resolve(); });
  mockLargura = 390;
  expect(screen.queryByRole('button', { name: 'Mandar para JOSE' })).toBeTruthy();
});

const entrega = { entrega: 'E1', destinatario: 'MERCADO', nfe: 1234, rota: v.rota, produto: 'Soja', placas: 'ABC1D23', endereco: 'Rua', municipio: 'São Paulo', uf: 'SP', janela_inicio: v.entrega_inicio, janela_fim: v.entrega_fim, chegou_em: '2027-01-01 09:00:00', situacao: 'Chegou', confirmada_em: null, ressalva: null };
const recebo = { cadastros: [{ razao_social: 'MERCADO', situacao: 'Ativo' }], entregas: [entrega], equipe: [] };
const NAO_GRAVOU = /A sua resposta não foi gravada/;
it.each([
  ['a entrega já terminou pelo canhoto', [], false],
  ['um colega confirmou antes, sem ressalva', [{ ...entrega, situacao: 'Confirmada', confirmada_em: '2027-01-01 09:30:00' }], false],
  ['foi gravada', [{ ...entrega, situacao: 'Confirmada', confirmada_em: '2027-01-01 09:30:00', ressalva: 'faltaram 3 sacos' }], true],
])('a ressalva do Recebedor: %s', async (_, entregas, gravou) => {
  await abrir({ 'recebedor.minhas': recebo, 'recebedor.confirmar': { ...recebo, entregas } }, '/frete/entrega');
  await fireEvent.press(await screen.findByRole('button', { name: 'Recebi com ressalva' }));
  await fireEvent.changeText(screen.getByLabelText('O que faltou ou chegou com problema'), 'faltaram 3 sacos ');
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar com esta ressalva' }));
  expect(await screen.findByText(gravou ? /^Entrega confirmada/ : NAO_GRAVOU)).toBeTruthy();
  expect(screen.queryByText(gravou ? NAO_GRAVOU : /^Entrega confirmada/)).toBeNull();
});

it('o repasse sem TAC continua cobrando a Transportadora, e leva à Carga dele', async () => {
  await abrir({ 'contratacao.meus': { fretes: [{ ...frete, repasse: { filho: null, carga: 'C9', pode: false } }], candidaturas: [] } }, '/frete/atribuir');
  expect(await screen.findByText('Repasse sem TAC')).toBeTruthy();
  expect(screen.queryByText(/No Mural/)).toBeNull();
  expect(screen.getByText(/Abra o repasse para ver os candidatos, convidar um TAC ou mudar o valor/)).toBeTruthy();
  expect(screen.getByRole('link', { name: /^Goiânia\/GO para São Paulo\/SP/ }).props.href).toBe('/frete/carga?c=C9');
});

it('a despesa apagada sai do recado, e a tela diz que apagou', async () => {
  const d = { name: 'D1', tipo: 'Pedágio', valor: 40, data: '2026-12-26', descricao: null, foto: false };
  const t = { viagem: 'V1', tipos: ['Pedágio'], hoje: '2026-12-26', despesas: [], total: 0 };
  await abrir({ 'despesa.da_viagem': t, 'despesa.lancar': { ...t, despesas: [d], total: 40 }, 'despesa.apagar': t }, '/frete/despesas?v=V1');
  await fireEvent.press(await screen.findByRole('radio', { name: 'Pedágio' }));
  await fireEvent.changeText(screen.getByLabelText('Valor (R$)'), '40');
  await fireEvent.press(screen.getByRole('button', { name: 'Lançar despesa' }));
  expect(await screen.findByText(/^Despesa lançada: Pedágio/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: /^Apagar, Pedágio/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar: apagar a despesa' }));
  expect(await screen.findByText(/^Despesa apagada: Pedágio/)).toBeTruthy();
  expect(screen.queryByText(/^Despesa lançada/)).toBeNull();
});

it('duas Viagens novas com a mesma rota têm nomes diferentes, pela data', async () => {
  await abrir({ 'atribuicao.minhas': { ...minhas, viagens: [v, { ...v, name: 'VIAGEM-2', coleta_inicio: '2027-01-05 08:00:00' }] } }, '/frete/motorista');
  expect(await screen.findByRole('button', { name: /^Aceitar a Viagem, .*coleta em 30\/12/ })).toBeTruthy(); // um só com cada nome
  expect(screen.getByRole('button', { name: /^Aceitar a Viagem, .*coleta em 05\/01/ })).toBeTruthy();
  expect(screen.getByRole('button', { name: /^Ouvir: Viagem nova, .*coleta em 05\/01/ })).toBeTruthy();
});

it('desmarcar o reboque manda a Viagem sem ele', async () => {
  await abrir({ 'contratacao.meus': { fretes: [frete], candidaturas: [] }, 'viagem.abrir': { viagem }, 'atribuicao.opcoes': op, 'atribuicao.atribuir': op }, '/frete/atribuir?f=F1');
  await fireEvent.press(await screen.findByRole('radio', { name: 'JOSE' }));
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Reboque RRR' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Mandar para JOSE' }));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'atribuicao.atribuir')?.corpo).toMatchObject({ reboques: [] }));
});

it('recusar um membro e salvar o repasse da Entidade de baixo mandam o que a tela diz', async () => {
  const p = { ...painel, membros: [m('p', 'ANA', '')], rede: [{ entidade: 'Entidade B', nivel: 1, percentual: 3, recebe: false, termo: false, admin: true, membros: null }] };
  await abrir({ 'entidade.minhas': { convites: [], entidades: ['Entidade A'] }, 'entidade.painel': p, 'entidade.responder': p, 'entidade.definir_percentual': p }, '/entidade');
  await fireEvent.press(await screen.findByRole('button', { name: 'Recusar ANA' }));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'entidade.responder')?.corpo).toMatchObject({ membro: 'p', aprovar: 0 }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Mudar o repasse de Entidade B' }));
  await fireEvent.changeText(screen.getByLabelText('Repasse de Entidade B (%)'), '2,5');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar o repasse de Entidade B' }));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'entidade.definir_percentual')?.corpo).toMatchObject({ entidade: 'Entidade B', percentual: '2.5' }));
});

it('a jornada salva é a que foi digitada, e a recusa dela aparece junto do campo', async () => {
  await abrir({ 'motorista.da_frota': { motoristas: [], empresa: true }, 'agenda.salvar_jornada': (c: { horas: number }) => (c.horas > 8 ? new Error('A jornada passa do limite da lei.') : { jornada: c.horas }) }, '/frete/motoristas');
  await fireEvent.press(await screen.findByRole('button', { name: 'Jornada dos empregados' }));
  await fireEvent.changeText(screen.getByLabelText('Horas por dia'), '20');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar a jornada' }));
  expect((await screen.findAllByText('A jornada passa do limite da lei.')).length).toBe(1);
  await fireEvent.changeText(screen.getByLabelText('Horas por dia'), '7,5');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar a jornada' }));
  expect(await screen.findByText(/usa 7,5 horas por dia/)).toBeTruthy();
});

it('deixar de dirigir chama o servidor com a frota certa', async () => {
  await abrir({ 'atribuicao.minhas': minhas, 'motorista.deixar': {} }, '/frete/motorista');
  await fireEvent.press(await screen.findByRole('button', { name: 'Deixar de dirigir para ZE' }));
  await waitFor(() => expect(chamadas.find((c) => c.metodo === 'motorista.deixar')?.corpo).toEqual({ motorista: 'M1' }));
});

const aCancelar = { frete: 'F1', situacao: 'Contratado', lado: 'Contratante', rota: v.rota, motivos: { 'Força maior': 'Ninguém' }, impedimento: null, cancelamento: null, a_encerrar: [], a_cancelar: [] };
const proposta = {
  name: 'CP1', lado: 'Contratado', situacao: 'Proposto', motivo: null, ativo: false, contratante_nome: 'EMBARCADORA', contratado: { nome: 'JOAO' }, inicio: '2026-12-26', fim: '2027-01-15', termina_em: '2027-01-15 23:59:59', aviso_dias: 3, aviso_de: null,
  veiculo_exigido: 'Truck', eixos_pedidos: 3, placas: null, eixos: 3, troca_placas: null, troca_eixos: null, preco_por: 'Km', valor_km: 6, rotas: [], forma_de_pagamento: 'PIX', prazo_dias_uteis: 5, adiantamento: 40, termos: ['Trocar o caminhão precisa do aceite da Empresa.'], fretes: [],
};
it.each([
  ['quem paga o quê, antes de cancelar', '/frete/cancelar?f=F1', 'Quem paga o quê'],
  ['a proposta de contrato, antes do aceite', '/frete/contratos', 'EMBARCADORA'],
  ['o Frete a atribuir', '/frete/atribuir?f=F1', 'Frete a atribuir'],
])('dá para ouvir %s', async (_, url, titulo) => {
  await abrir({ 'cancelamento.abrir': aCancelar, 'periodo.meus': { contratos: [proposta], veiculos: [], pode_propor: false }, 'contratacao.meus': { fretes: [frete], candidaturas: [] }, 'viagem.abrir': { viagem }, 'atribuicao.opcoes': op }, url);
  expect(await screen.findByRole('button', { name: `Ouvir: ${titulo}` })).toBeTruthy();
});

it('antes de publicar o repasse, a Transportadora confere quanto paga, quando e como', async () => {
  await abrir({ 'repasse.abrir': { frete: 'F1', rota: v.rota, impedimento: null, avisos: ['Você paga o TAC.'], tipo_carga: 'Carga Geral', produto: 'Soja', peso_kg: 1000, eixos: 3, veiculo_exigido: 'Truck', coleta_inicio: v.coleta_inicio, coleta_fim: v.coleta_fim, distancia_km: 780, carga: null } }, '/frete/repasse?f=F1');
  await fireEvent.changeText(await screen.findByLabelText('Valor que você paga ao TAC (R$)'), '5100');
  await fireEvent.changeText(screen.getByLabelText('Adiantamento (R$)'), '1000');
  await fireEvent.changeText(screen.getByLabelText('Prazo para pagar (dias úteis, no máximo 30)'), '10');
  const confere = within(screen.getByLabelText('Confira antes de publicar'));
  expect(confere.getByText('R$ 5.100,00')).toBeTruthy();
  expect(confere.getByText('R$ 1.000,00')).toBeTruthy();
  expect(confere.getByText('R$ 4.100,00 em até 10 dias úteis, por PIX')).toBeTruthy();
});

it('de Atribuir Frete a Meus motoristas, e da Viagem às Despesas, dá para voltar ao mesmo Frete', async () => {
  await abrir({ 'contratacao.meus': { fretes: [frete], candidaturas: [] }, 'viagem.abrir': { viagem }, 'atribuicao.opcoes': op, 'motorista.da_frota': { motoristas: [], empresa: true }, 'despesa.da_viagem': { viagem: 'V1', tipos: ['Pedágio'], hoje: '2026-12-26', despesas: [], total: 0 } }, '/frete/atribuir?f=F1');
  await fireEvent.press((await screen.findAllByRole('link', { name: 'Meus motoristas' })).at(-1)!);
  expect((await screen.findByRole('link', { name: 'Voltar a Quem vai levar' })).props.href).toBe('/frete/atribuir?f=F1');
  await act(async () => router.push('/frete/despesas?v=V1&f=F1'));
  expect((await screen.findByRole('link', { name: 'Voltar à Viagem' })).props.href).toBe('/frete/viagem?f=F1');
});
