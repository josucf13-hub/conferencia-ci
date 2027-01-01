import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

import { apagarTudo, guardar, listar } from '../src/rascunho-guardado';
import { abrirViagem, falta, type Viagem } from '../src/viagem';

let mockLargura = 390;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }),
}));
// O armazém é um Map, e o `online` da janela, um EventTarget, como em nota-sem-sinal.test.tsx (o porquê está lá).
jest.mock('../src/rascunho-guardado', () => {
  const lista = new Map<string, Record<string, unknown>>();
  return {
    guardar: async (id: string, corpo: Record<string, unknown>) => void lista.set(id, corpo),
    listar: async () => [...lista].map(([id, corpo]) => ({ id, corpo })),
    remover: async (id: string) => void lista.delete(id),
    apagarTudo: async () => lista.clear(),
  };
});

// Formato de rota.nucleo.motorista e rota.frete.atribuicao (rota/frete/test_motorista.py). Dados FICTÍCIOS.
const doMotorista = {
  name: 'VIAGEM-1', frete: 'F1', situacao: 'Aguardando Motorista', responder_ate: '2026-12-30 10:00:00', rota: 'Goiânia/GO para São Paulo/SP', placas: 'TST2B22', dono: 'ZE DA ESTRADA',
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', entrega_inicio: '2027-01-01 08:00:00', entrega_fim: '2027-01-01 18:00:00', distancia_km: 780,
};
const emOrdem = { situacao: 'Em ordem', texto: 'Conferida.', cnh: { numero: '01234567890', categoria: 'AE', validade: '2030-05-10' } };
const minhas = { viagens: [doMotorista], cnh: emOrdem, dirijo_para: [{ name: 'M1', dono: 'ZE DA ESTRADA', empregado: false }] };
const parada = { parada: 'P1', ordem: 1, tipo: 'Coleta', situacao: 'Concluída', cep: '74000000', municipio: 'Goiânia', uf: 'GO', endereco: 'Rua Fictícia, 10', janela_inicio: '', janela_fim: '' };
const viagem = {
  name: 'VIAGEM-1', frete: 'F1', carga: 'CARGA-1', situacao: 'A atribuir', rota: doMotorista.rota, faltam: [], dirijo: false, so_dirijo: false, atribuo: true, condutor: null,
  contratante_nome: 'EMBARCADORA FICTICIA', contratado: { nome: 'ZE DA ESTRADA' }, placas: 'TST2B22', nota: null, paradas: [parada, { ...parada, parada: 'P2', ordem: 2, tipo: 'Entrega', situacao: 'Pendente' }],
};
const opcoes = {
  situacao: 'A atribuir', pode_mudar: true, eu_dirijo: true, atual: null, motorista: null, responder_ate: null, placas: 'TST2B22', veiculo: 'V2', reboques: [],
  motoristas: [{ name: 'M1', nome: 'JOSE DO VOLANTE', situacao: 'Ativo', aviso: null }, { name: 'M2', nome: 'ANA SEM CONVITE', situacao: 'Convidado', aviso: null }],
  veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23' }, { name: 'V2', tipo: 'Tração', placa: 'TST2B22' }],
};

const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, any> = {};
beforeEach(async () => {
  await apagarTudo();
  mockLargura = 390;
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
const mostrar = async (r: Record<string, any>, url: string) => {
  respostas = r;
  await renderRouter('./src/app', { initialUrl: url });
};
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;
const tocar = async (name: string) => fireEvent.press(await screen.findByRole('button', { name }));

it('o link do convite diz quem convidou, e o motorista aceita', async () => {
  await mostrar({ 'motorista.abrir_convite': { dono: 'ZE DA ESTRADA', nome: 'JOSE', empregado: true }, 'motorista.aceitar': [], 'atribuicao.minhas': minhas }, '/frete/motorista?convite=abc');
  expect(await screen.findByText(/ZE DA ESTRADA convidou você, JOSE/)).toBeTruthy();
  expect(screen.getByText(/motorista empregado: a jornada segue a CLT/)).toBeTruthy();
  await tocar('Aceitar o convite');
  await waitFor(() => expect(enviado('motorista.aceitar')).toEqual({ codigo: 'abc' }));
  expect(await screen.findByRole('button', { name: 'Aceitar a Viagem' })).toBeTruthy();
});

it('sem entrar, o link do convite manda entrar com o CPF', async () => {
  await mostrar({ 'motorista.abrir_convite': { entrar: true } }, '/frete/motorista?convite=abc');
  expect(await screen.findByRole('link', { name: 'Entrar' })).toBeTruthy();
});

it('o motorista vê a rota e os horários sem valor, e aceita ou recusa', async () => {
  const aceita = { ...minhas, viagens: [{ ...doMotorista, situacao: 'Atribuída' }] };
  await mostrar({ 'atribuicao.minhas': minhas, 'atribuicao.responder': (c: { aceita: number }) => (c.aceita ? aceita : { ...minhas, viagens: [] }) }, '/frete/motorista');
  expect(await screen.findByText(/Responda até 30\/12.* 10:00/)).toBeTruthy();
  expect(screen.queryByText(/R\$/)).toBeNull();
  await tocar('Aceitar a Viagem');
  expect(await screen.findByRole('link', { name: 'Abrir a Viagem' })).toBeTruthy();
  expect(screen.getByText('Atribuída')).toBeTruthy();
  expect(screen.getByText('Viagem aceita. Ela está em Suas Viagens.')).toBeTruthy();
  expect(enviado('atribuicao.responder')).toEqual({ viagem: 'VIAGEM-1', aceita: 1 });
});

it('a Viagem nova vem antes da CNH e do resto, com o que decidir e as duas respostas iguais no alcance', async () => {
  const semCnh = { situacao: 'Falta', texto: 'Informe a sua CNH para dirigir.', cnh: null };
  await mostrar({ 'atribuicao.minhas': { ...minhas, cnh: semCnh, viagens: [{ ...doMotorista, name: 'VIAGEM-0', situacao: 'Atribuída', rota: 'Goiânia/GO para Santos/SP' }, doMotorista], recusas: [], dias_da_recusa: 7 } }, '/frete/motorista');
  const titulos = (await screen.findAllByRole('heading')).map((h) => h.props.children);
  expect(titulos).toEqual(['Motorista', 'Viagem nova para você', 'CNH', 'Suas Viagens', 'Dirijo para']);
  const convite = within(screen.getByLabelText('Viagem nova: Goiânia/GO para São Paulo/SP'));
  expect(convite.getByText('Coleta em Goiânia/GO')).toBeTruthy();
  expect(convite.getByText('TST2B22')).toBeTruthy();
  expect(convite.getByText('780 km')).toBeTruthy();
  expect(convite.getByText(/Sem resposta até lá, a Viagem volta para ZE DA ESTRADA\. Recusar não conta contra você\./)).toBeTruthy();
  expect(convite.getByText(/a sua CNH precisa estar em ordem/)).toBeTruthy();
  expect(convite.getByRole('button', { name: 'Aceitar a Viagem' })).toBeTruthy();
  expect(convite.getByRole('button', { name: 'Recusar' })).toBeTruthy(); // na mesma placa, sem passo a mais
  const cheio = (nome: string) => [screen.getByRole('button', { name: nome }).props.style].flat(5).some((x) => x?.backgroundColor);
  expect([cheio('Aceitar a Viagem'), cheio('Conferir a CNH')]).toEqual([false, true]); // sem a CNH em ordem o servidor recusa o aceite
});

it('com duas Viagens novas, cada botão diz de qual delas é', async () => {
  const outra = { ...doMotorista, name: 'VIAGEM-2', rota: 'Goiânia/GO para Santos/SP', responder_ate: '2026-12-30 09:00:00' };
  await mostrar({ 'atribuicao.minhas': { ...minhas, viagens: [doMotorista, outra], recusas: [], dias_da_recusa: 7 }, 'atribuicao.responder': { ...minhas, viagens: [doMotorista], recusas: [], dias_da_recusa: 7 } }, '/frete/motorista');
  expect(await screen.findAllByLabelText(/^Viagem nova, /).then((x) => x.map((p) => p.props['aria-label']))).toEqual([`Viagem nova, ${outra.rota}, coleta em 30/12/2026 08:00`, `Viagem nova, ${doMotorista.rota}, coleta em 30/12/2026 08:00`]); // a que vence antes, primeiro
  await tocar(`Recusar, ${outra.rota}, coleta em 30/12/2026 08:00`);
  await waitFor(() => expect(enviado('atribuicao.responder')).toEqual({ viagem: 'VIAGEM-2', aceita: 0 }));
  expect(await screen.findByRole('button', { name: 'Recusar' })).toBeTruthy();
});

it('se o prazo passou antes da resposta, diz o que houve e tira a Viagem da tela', async () => {
  let venceu = false;
  await mostrar({ 'atribuicao.minhas': () => ({ ...minhas, viagens: venceu ? [] : [doMotorista], recusas: [], dias_da_recusa: 7 }), 'atribuicao.responder': () => { venceu = true; return new Error('Esta atribuição não vale mais. Atualize a tela.'); } }, '/frete/motorista');
  await tocar('Aceitar a Viagem');
  expect(await screen.findByText('Nenhuma Viagem para você agora')).toBeTruthy();
  expect(screen.getByText('Esta Viagem não espera mais a sua resposta: o prazo venceu ou quem mandou mudou a escolha.')).toBeTruthy();
});

it('ao voltar para a tela ela lê de novo, e o motivo que estava sendo escolhido fica', async () => {
  let lida = { ...minhas, viagens: [{ ...doMotorista, empregado: true }], recusas: [], dias_da_recusa: 7 };
  await mostrar({ 'atribuicao.minhas': () => lida, 'repasse.abrir': new Error('Só para o teste.') }, '/frete/motorista');
  await tocar('Não posso ir');
  await fireEvent.press(screen.getByRole('radio', { name: 'Descanso' }));
  await act(async () => router.push('/frete/repasse'));
  lida = { ...lida, viagens: [...lida.viagens, { ...doMotorista, name: 'VIAGEM-3', situacao: 'Atribuída', rota: 'Goiânia/GO para Santos/SP', empregado: true }] };
  await act(async () => router.back());
  expect(await screen.findByText('Suas Viagens')).toBeTruthy();
  expect(screen.getByRole('radio', { name: 'Descanso', checked: true })).toBeTruthy();
});

it('com o Frete desligado, a tela do Motorista mostra só o aviso', async () => {
  await mostrar({ 'atribuicao.minhas': new Error('O Frete ainda não está aberto.') }, '/frete/motorista');
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('button')).toEqual([]);
  expect(screen.queryAllByRole('link')).toEqual([]);
});

it('o dono escolhe quem dirige e com qual caminhão; a agenda que barra mostra o motivo e aceita revisão', async () => {
  let vez = 0;
  await mostrar({
    'viagem.abrir': { agora: '2026-12-29 08:00:00', viagem }, 'atribuicao.opcoes': opcoes, 'atribuicao.pedir_revisao': {},
    'atribuicao.atribuir': () => (vez++ ? { ...opcoes, situacao: 'Aguardando Motorista', atual: 'JOSE DO VOLANTE', motorista: 'M1', responder_ate: '2026-12-29 10:00:00' } : { ...opcoes, agenda: { motivo: 'Esta Carga não cabe na agenda de quem dirige.', revisao: null } }),
  }, '/frete/viagem?f=F1');
  await tocar('Mandar a Viagem');
  expect(await screen.findByText('Escolha quem dirige.')).toBeTruthy();
  expect(screen.queryByText('ANA SEM CONVITE')).toBeNull(); // só quem aceitou o convite
  await fireEvent.press(screen.getByRole('radio', { name: 'JOSE DO VOLANTE' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'ABC1D23' }));
  await tocar('Mandar para JOSE DO VOLANTE');
  expect(await screen.findByText('Esta Carga não cabe na agenda de quem dirige.')).toBeTruthy();
  expect(enviado('atribuicao.atribuir')).toEqual({ viagem: 'VIAGEM-1', motorista: 'M1', veiculo: 'V1', reboques: [] });
  await tocar('Pedir revisão');
  await waitFor(() => expect(enviado('atribuicao.pedir_revisao')).toMatchObject({ viagem: 'VIAGEM-1', motorista: 'M1', veiculo: 'V1' }));
  expect(await screen.findByText(/JOSE DO VOLANTE tem até 29\/12.* 10:00 para aceitar/)).toBeTruthy();
});

it('quem atribui e pode emitir informa quem recebe, e o CIOT sai no mesmo toque (#113)', async () => {
  const ciot = { gerando: false, posso: true, quem_emite: [], pede_destinatario: true, faltam: [], recusado: null };
  await mostrar({
    'viagem.abrir': { agora: '2026-12-29 08:00:00', viagem }, 'atribuicao.opcoes': { ...opcoes, ciot },
    'atribuicao.atribuir': { ...opcoes, situacao: 'Aguardando Motorista', atual: 'JOSE DO VOLANTE', motorista: 'M1', responder_ate: '2026-12-29 10:00:00', ciot: { ...ciot, gerando: true } },
  }, '/frete/viagem?f=F1');
  await fireEvent.press(await screen.findByRole('radio', { name: 'JOSE DO VOLANTE' }));
  await fireEvent.changeText(screen.getByLabelText('CPF ou CNPJ de quem recebe a carga'), '11222333000181');
  await tocar('Mandar para JOSE DO VOLANTE');
  expect(await screen.findByText(/O app pediu o CIOT à ANTT/)).toBeTruthy();
  expect(enviado('atribuicao.atribuir')).toMatchObject({ motorista: 'M1', destinatario: '11222333000181' });
});

it('com um caminhão e sem motorista, não há o que escolher', async () => {
  const minha = { ...viagem, situacao: 'Atribuída', dirijo: true };
  await mostrar({ 'viagem.abrir': { agora: '2026-12-29 08:00:00', viagem: minha }, 'atribuicao.opcoes': { ...opcoes, situacao: 'Atribuída', atual: 'ZE', motoristas: [] } }, '/frete/viagem?f=F1');
  await waitFor(() => expect(chamadas.some((c) => c.metodo === 'atribuicao.opcoes')).toBe(true));
  await act(async () => {});
  expect(screen.queryByText('Quem dirige')).toBeNull();
});

it('os motoristas do dono: salvar com a marca de empregado e convidar', async () => {
  const jose = { name: 'M1', nome: 'JOSE', cpf: '12345678909', celular: null, email: 'jose@exemplo.com', empregado: 1, situacao: 'Sem convite', convite_vencido: false };
  await mostrar({ 'motorista.da_frota': { motoristas: [], aviso: null, empresa: true }, 'motorista.salvar': { motoristas: [jose], aviso: null, empresa: true }, 'motorista.convidar': { motoristas: [{ ...jose, situacao: 'Convidado' }], aviso: null, empresa: true } }, '/frete/motoristas');
  await fireEvent.changeText(await screen.findByLabelText('Nome do motorista'), 'JOSE');
  await fireEvent.press(screen.getByRole('radio', { name: 'É empregado, com carteira assinada' }));
  expect(screen.getByText(/não contrata nem subcontrata esta pessoa como Caminhoneiro.*localização no trajeto é escolha dela: você não pode exigir isso pelo app/)).toBeTruthy();
  await tocar('Salvar motorista');
  await waitFor(() => expect(enviado('motorista.salvar')).toMatchObject({ nome: 'JOSE', empregado: 1 }));
  await tocar('Convidar JOSE');
  expect(await screen.findByText(/Convite enviado, esperando a resposta/)).toBeTruthy();
});

const daFrota = (nome: string, mais = {}) => ({ name: nome, nome, cpf: '12345678909', celular: null, email: `${nome.toLowerCase()}@exemplo.com`, empregado: 0, situacao: 'Ativo', convite_vencido: false, ...mais });
const frotaCheia = { motoristas: [daFrota('ANA'), daFrota('BETO', { situacao: 'Convidado' }), daFrota('CAIO', { situacao: 'Convidado', convite_vencido: true }), daFrota('DORA', { situacao: 'Sem convite' })], aviso: null, empresa: true };

it('quem precisa de convite ou espera resposta vem primeiro, e convidar outro é a ação principal', async () => {
  await mostrar({ 'motorista.da_frota': frotaCheia }, '/frete/motoristas');
  expect((await screen.findAllByLabelText(/^(ANA|BETO|CAIO|DORA)$/)).map((a) => a.props['aria-label'])).toEqual(['CAIO', 'DORA', 'BETO', 'ANA']);
  const de = (nome: string) => within(screen.getByLabelText(nome));
  expect(de('CAIO').getByText('Convite venceu')).toBeTruthy();
  expect(de('CAIO').getByRole('button', { name: 'Reenviar o convite a CAIO' })).toBeTruthy();
  expect(de('BETO').getByText('Esperando resposta')).toBeTruthy();
  expect(de('ANA').getByText('Já entra no app')).toBeTruthy();
  expect(screen.queryByLabelText('Nome do motorista')).toBeNull();
  await tocar('Convidar outro motorista');
  expect(screen.getByLabelText('Nome do motorista')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Convidar outro motorista' })).toBeNull();
});

it('Mudar abre os campos na linha da pessoa, e a volta para a tela não apaga o que foi digitado', async () => {
  let frota = frotaCheia;
  await mostrar({ 'motorista.da_frota': () => frota, 'repasse.abrir': new Error('Só para o teste.') }, '/frete/motoristas');
  await tocar('Mudar BETO');
  await fireEvent.changeText(within(screen.getByLabelText('BETO')).getByLabelText('Celular (WhatsApp)'), '62999990000');
  await act(async () => router.push('/frete/repasse'));
  frota = { ...frotaCheia, motoristas: frotaCheia.motoristas.map((m) => (m.nome === 'BETO' ? { ...m, situacao: 'Ativo' } : m)) };
  await act(async () => router.back());
  await waitFor(() => expect(within(screen.getByLabelText('BETO')).getByText('Já entra no app')).toBeTruthy()); // aceitou nesse meio-tempo
  expect(screen.getByLabelText('Celular (WhatsApp)').props.value).toBe('(62) 99999-0000');
});

it('no computador, os motoristas vêm em tabela', async () => {
  mockLargura = 1280;
  await mostrar({ 'motorista.da_frota': frotaCheia }, '/frete/motoristas');
  for (const coluna of ['Motorista', 'Situação', 'Vínculo']) expect(await screen.findByText(coluna, { includeHiddenElements: true })).toBeTruthy();
  expect(within(screen.getByLabelText('ANA')).getByText('Não é empregado')).toBeTruthy();
});

it('sem motorista, os campos já vêm abertos', async () => {
  await mostrar({ 'motorista.da_frota': { motoristas: [], aviso: null, empresa: false } }, '/frete/motoristas');
  expect(await screen.findByText('Nenhum motorista ainda')).toBeTruthy();
  expect(screen.getByLabelText('Nome do motorista')).toBeTruthy();
});

it('se os motoristas não vierem, a tela deixa tentar de novo', async () => {
  await mostrar({ 'motorista.da_frota': new Error('Só o Gestor cuida dos motoristas.') }, '/frete/motoristas');
  expect(await screen.findByText('Só o Gestor cuida dos motoristas.')).toBeTruthy();
  respostas['motorista.da_frota'] = frotaCheia;
  await tocar('Tentar de novo');
  expect(await screen.findByLabelText('ANA')).toBeTruthy();
});

it('o empregado confirma ou diz que não pode ir, com o motivo e sem detalhe', async () => {
  const semViagem = { ...minhas, viagens: [], recusas: [{ name: 'R1', motivo: 'Saúde', quando: '2026-12-29 09:00:00', rota: doMotorista.rota }], dias_da_recusa: 7 };
  await mostrar({ 'atribuicao.minhas': { ...minhas, viagens: [{ ...doMotorista, empregado: true }], recusas: [], dias_da_recusa: 7 }, 'atribuicao.responder': semViagem }, '/frete/motorista');
  expect(await screen.findByRole('button', { name: 'Confirmar' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Recusar' })).toBeNull();
  await tocar('Não posso ir');
  await tocar('Enviar a resposta');
  expect(await screen.findByText('Escolha o motivo.')).toBeTruthy();
  expect(screen.getByText(/Só o Gestor de ZE DA ESTRADA lê o motivo, no app, e ele é apagado em 7 dias. Não precisa dar detalhe/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'Saúde' }));
  await tocar('Enviar a resposta');
  expect(await screen.findByText(/Motivo: Saúde\. A resposta é apagada depois de 7 dias/)).toBeTruthy();
  expect(enviado('atribuicao.responder')).toEqual({ viagem: 'VIAGEM-1', aceita: 0, motivo: 'Saúde' });
});

it('o Gestor lê o motivo na Viagem, e o Operador só sabe quem não pode ir', async () => {
  const recusa = { nome: 'JOSE DO VOLANTE', motivo: 'Saúde', quando: '2026-12-29 09:00:00' };
  await mostrar({ 'viagem.abrir': { agora: '2026-12-29 10:00:00', viagem }, 'atribuicao.opcoes': { ...opcoes, recusas: [recusa, { ...recusa, motivo: null, quando: '2026-12-29 08:00:00' }] } }, '/frete/viagem?f=F1');
  expect(await screen.findByText(/JOSE DO VOLANTE disse que não pode ir.*Motivo: Saúde/)).toBeTruthy();
  expect(screen.getByText(/O motivo aparece só para o Gestor/)).toBeTruthy();
});

it('tirar a marca de empregado mostra o aviso da CLT e manda a confirmação', async () => {
  const jose = { name: 'M1', nome: 'JOSE', cpf: '12345678909', celular: null, email: null, empregado: 1, situacao: 'Ativo', convite_vencido: false };
  const frota = { motoristas: [jose], aviso: null, empresa: true };
  await mostrar({ 'motorista.da_frota': frota, 'motorista.salvar': frota }, '/frete/motoristas');
  await tocar('Mudar JOSE');
  expect(screen.queryByText(/art\. 9º/)).toBeNull();
  await fireEvent.press(screen.getByRole('radio', { name: 'Dirige, mas não é empregado' }));
  expect(screen.getByText(/CLT, no art\. 9º, diz que "Serão nulos de pleno direito os atos praticados/)).toBeTruthy();
  await tocar('Salvar motorista');
  await waitFor(() => expect(enviado('motorista.salvar')).toMatchObject({ motorista: 'M1', empregado: 0, nao_e_mais_empregado: false })); // o servidor recusa
  await tocar('Mudar JOSE');
  await fireEvent.press(screen.getByRole('radio', { name: 'Dirige, mas não é empregado' }));
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Confirmo que JOSE não é mais empregado' }));
  await tocar('Salvar motorista');
  await waitFor(() => expect(enviado('motorista.salvar')).toMatchObject({ empregado: 0, nao_e_mais_empregado: true }));
});

it('remover o empregado ou pôr outro CPF no lugar dele também pede a confirmação', async () => {
  const jose = { name: 'M1', nome: 'JOSE', cpf: '12345678909', celular: null, email: null, empregado: 1, situacao: 'Ativo', convite_vencido: false };
  const frota = { motoristas: [jose], aviso: null, empresa: true };
  await mostrar({ 'motorista.da_frota': frota, 'motorista.salvar': frota, 'motorista.remover': frota }, '/frete/motoristas');
  await tocar('Mudar JOSE');
  await fireEvent.changeText(screen.getByLabelText('CPF do motorista'), '98765432100');
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Confirmo que JOSE não é mais empregado' }));
  await tocar('Salvar motorista');
  await waitFor(() => expect(enviado('motorista.salvar')).toMatchObject({ cpf: '98765432100', empregado: 1, nao_e_mais_empregado: true }));
  await tocar('Remover JOSE');
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Confirmo que JOSE não é mais empregado' }));
  await tocar('Remover JOSE');
  await waitFor(() => expect(enviado('motorista.remover')).toMatchObject({ motorista: 'M1', nao_e_mais_empregado: true }));
});

it('quem só dirige espera os documentos, e a cópia do aparelho some quando a Viagem vai para outro', async () => {
  const dele = { ...viagem, so_dirijo: true, dirijo: true, atribuo: false, contratado: null, situacao: 'Carregado', nota: { autorizada: false } } as unknown as Viagem;
  expect(falta(dele, dele.paradas[0])).toMatch(/aguardando documentos.*Quem emite é quem tem o caminhão/);
  await guardar('viagem', { copia: true, viagem: dele, ancora: { servidor: '2026-12-29 08:00:00' } } as never);
  globalThis.fetch = jest.fn(async () => ({ ok: false, status: 403, json: async () => ({ exception: 'PermissionError' }) })) as unknown as typeof fetch;
  await expect(abrirViagem('F1')).rejects.toThrow();
  expect((await listar()).some((r) => r.id === 'viagem')).toBe(false);
});

it('na Nota, o Caminhoneiro com 2 caminhões escolhe o caminhão e quem dirige', async () => {
  const veiculos = [...opcoes.veiculos, { name: 'R1', tipo: 'Reboque', placa: 'REB1D23' }];
  await mostrar({ 'empresa.minha': { empresa: null }, 'cadastro.meu_cadastro': { veiculos }, 'motorista.da_frota': { motoristas: [{ name: 'M1', nome: 'JOSE DO VOLANTE' }] }, 'eventos.mdfe_abertos': [] }, '/nota?mao=1');
  await fireEvent.press(await screen.findByRole('radio', { name: 'TST2B22' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'JOSE DO VOLANTE' }));
  expect(screen.getByRole('radio', { name: 'Eu dirijo' })).toBeTruthy();
  expect(screen.getByRole('checkbox', { name: 'Reboque REB1D23', checked: true })).toBeTruthy();
  expect(chamadas.filter((c) => c.metodo === 'eventos.mdfe_abertos').length).toBe(1); // só depois de escolher, e só o deste caminhão
});
