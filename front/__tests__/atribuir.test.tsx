import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';
import { router } from 'expo-router';

let mockLargura = 390;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }),
}));

// Atribuir Frete (#127). Formatos de rota.frete.contratacao.meus, viagem.abrir e atribuicao (opcoes, atribuir). Dados FICTÍCIOS.
const frete = {
  name: 'F1', carga: 'C1', situacao: 'Contratado', rota: 'Goiânia/GO para Araguari/MG', lado: 'Contratado', coleta_inicio: '2099-01-10 08:00:00', coleta_fim: '2099-01-10 14:00:00', viagem: 'A atribuir',
  contratante_nome: 'LIMA FICTICIA', contratado: { nome: 'TRANSPORTADORA FICTICIA' }, placas: 'TST2B22', faltam: [], a_encerrar: [], valor: 6000, piso: 5000, eixos: 5, adiantamento: 0, prazo_dias_uteis: 10,
  repasse: { filho: null, carga: null, pode: true },
};
const antes = { ...frete, name: 'F2', carga: 'C2', rota: 'Formosa/GO para Planaltina/DF', coleta_inicio: '2099-01-09 08:00:00', coleta_fim: '2099-01-09 10:00:00', placas: 'ABC1D23', valor: 2100.5 };
const espera = { ...frete, name: 'F3', carga: 'C3', rota: 'Goiânia/GO para Santos/SP', viagem: 'Aguardando Motorista', repasse: { filho: null, carga: null, pode: false } };
const atribuida = { ...espera, name: 'F4', carga: 'C4', rota: 'Catalão/GO para Uberaba/MG', viagem: 'Atribuída' };
const naEstrada = { ...espera, name: 'F5', carga: 'C5', rota: 'Rio Verde/GO para Goiânia/GO', viagem: 'Em trânsito', situacao: 'Em execução' };
const doOutroLado = { ...frete, name: 'F6', carga: 'C6', rota: 'Anápolis/GO para Brasília/DF', lado: 'Contratante' };
const cancelado = { ...frete, name: 'F7', carga: 'C7', rota: 'Jataí/GO para Goiânia/GO', situacao: 'Cancelado', viagem: 'Cancelada' };
const noMural = { ...frete, name: 'F8', carga: 'C8', rota: 'Itumbiara/GO para Uberlândia/MG', repasse: { filho: null, carga: 'C9', pode: false } };

const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, any> = {};
beforeEach(() => {
  mockLargura = 390;
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').slice(-2).join('.');
    const corpo = init?.body ? JSON.parse(init.body) : undefined;
    chamadas.push({ metodo, corpo });
    const r = respostas[metodo];
    const lido = await (typeof r === 'function' ? r(corpo) : r);
    if (lido instanceof Error) return { ok: false, json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: lido.message })]) }) };
    return { ok: true, json: async () => ({ message: lido ?? {} }) };
  }) as unknown as typeof fetch;
});
const abrir = async (r: Record<string, any>, url = '/frete/atribuir') => {
  respostas = r;
  await renderRouter('./src/app', { initialUrl: url });
};
const meus = (...fretes: unknown[]) => ({ 'contratacao.meus': { fretes, candidaturas: [] } });
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;
const tocar = async (name: string | RegExp) => fireEvent.press(await screen.findByRole('button', { name }));
const linhas = () => screen.getAllByText(/^[^.:]+\/[A-Z]{2} para [^.:]+\/[A-Z]{2}$/).map((t) => t.props.children);

it('lista o que falta atribuir, a coleta mais próxima primeiro; depois quem espera resposta', async () => {
  await abrir(meus(espera, frete, atribuida, naEstrada, antes, doOutroLado, cancelado));
  expect(await screen.findByText('Escolha quem dirige')).toBeTruthy();
  expect(linhas()).toEqual([antes.rota, frete.rota, espera.rota]); // nem o da estrada, nem o que ela contratou, nem o cancelado
  expect(screen.getByText('Esperando resposta')).toBeTruthy();
  expect(screen.getByText(/Coleta até 09\/01\/2099 10:00\..*ABC1D23.*R\$\s2\.100,50/)).toBeTruthy();
  await tocar('Já atribuídos (1)');
  expect(linhas()).toContain(atribuida.rota);
});

it('nada a atribuir: diz quando o Frete aparece aqui e leva ao Mural', async () => {
  await abrir(meus(naEstrada));
  expect(await screen.findByText('Nenhum Frete para atribuir')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Abrir o Mural' })).toBeTruthy();
});

it('enquanto busca, diz o que está buscando; se falhar, deixa tentar de novo', async () => {
  let responder: (r: unknown) => void = () => {};
  await abrir({ 'contratacao.meus': () => new Promise((r) => (responder = r)) });
  expect(await screen.findByLabelText('Buscando os Fretes que esperam quem dirige')).toBeTruthy();
  await act(async () => responder(new Error('Sem resposta do servidor.')));
  expect(await screen.findByText('Sem resposta do servidor.')).toBeTruthy();
  expect(screen.queryByText('Nenhum Frete para atribuir')).toBeNull();
  respostas = meus(frete);
  await tocar('Tentar de novo');
  expect(await screen.findByText('Escolha quem dirige')).toBeTruthy();
});

it('com o Frete desligado, só o aviso', async () => {
  await abrir({ 'contratacao.meus': new Error('O Frete ainda não está aberto.') });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('button')).toEqual([]);
  expect(screen.queryAllByRole('link')).toEqual([]);
});

// rota.frete.viagem.abrir diz o nome da Viagem de cada Frete; rota.frete.atribuicao.opcoes, quem pode dirigir.
const viagem = { name: 'VIAGEM-1', frete: 'F1', carga: 'C1', situacao: 'A atribuir', rota: frete.rota, faltam: [], dirijo: false, so_dirijo: false, atribuo: true, empresa: true, condutor: null, contratado: frete.contratado, placas: 'TST2B22', paradas: [], nota: null };
const abriu = (situacao = 'A atribuir') => ({ agora: '2099-01-08 08:00:00', viagem: { ...viagem, situacao } });
const opcoes = {
  viagem: 'VIAGEM-1', frete: 'F1', situacao: 'A atribuir', pode_mudar: true, eu_dirijo: false, atual: null, motorista: null, responder_ate: null, placas: 'TST2B22', veiculo: 'V2', reboques: ['R1'],
  motoristas: [{ name: 'M1', nome: 'JOSE DO VOLANTE', situacao: 'Ativo', aviso: null }, { name: 'M2', nome: 'ANA SEM CONVITE', situacao: 'Convidado', aviso: null }, { name: 'M3', nome: 'RUI DO ASFALTO', situacao: 'Ativo', aviso: 'RUI DO ASFALTO não pode dirigir agora: há uma pendência no cadastro. O motivo aparece para RUI DO ASFALTO no app.' }],
  veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23' }, { name: 'V2', tipo: 'Tração', placa: 'TST2B22' }, { name: 'R1', tipo: 'Reboque', placa: 'REB1D23' }], recusas: [], ciot: null,
};
const esperando = { ...opcoes, situacao: 'Aguardando Motorista', atual: 'JOSE DO VOLANTE', motorista: 'M1', veiculo: 'V1', placas: 'ABC1D23', responder_ate: '2099-01-08 10:00:00' };
const conflito = { ...opcoes, agenda: { motivo: 'Esta Carga não cabe na agenda de quem dirige.', revisao: null } };
const escolher = async (nome: string) => fireEvent.press(await screen.findByRole('radio', { name: nome }));

it('da lista abre a escolha, manda para o Motorista com o caminhão e diz até quando ele responde', async () => {
  let situacao = 'A atribuir';
  await abrir({
    'contratacao.meus': () => ({ fretes: [{ ...frete, viagem: situacao }, antes], candidaturas: [] }), 'viagem.abrir': () => abriu(situacao), 'atribuicao.opcoes': () => (situacao === 'A atribuir' ? opcoes : esperando),
    'atribuicao.atribuir': () => { situacao = 'Aguardando Motorista'; return esperando; },
  });
  await fireEvent.press(await screen.findByText(frete.rota));
  expect(await screen.findByRole('heading', { name: 'Quem vai levar?' })).toBeTruthy();
  await escolher('JOSE DO VOLANTE');
  expect(enviado('viagem.abrir')).toEqual({ frete: 'F1' });
  await escolher('ABC1D23');
  await tocar('Mandar para JOSE DO VOLANTE');
  expect(await screen.findByText(/JOSE DO VOLANTE tem até 08\/01\/2099 10:00 para aceitar/)).toBeTruthy();
  expect(enviado('atribuicao.atribuir')).toEqual({ viagem: 'VIAGEM-1', motorista: 'M1', veiculo: 'V1', reboques: ['R1'] });
  expect(screen.queryByRole('button', { name: 'Mandar para JOSE DO VOLANTE' })).toBeNull(); // trocar fica recolhido
  expect(await screen.findByRole('link', { name: 'Atribuir o próximo Frete' })).toBeTruthy();
});

it('se a agenda não deixa, diz o motivo e guarda a escolha; com outra pessoa, o motivo sai', async () => {
  await abrir({ ...meus(frete), 'viagem.abrir': abriu(), 'atribuicao.opcoes': opcoes, 'atribuicao.atribuir': conflito, 'atribuicao.pedir_revisao': {} }, '/frete/atribuir?f=F1');
  await tocar('Mandar a Viagem');
  expect(await screen.findByText('Escolha quem dirige.')).toBeTruthy();
  expect(enviado('atribuicao.atribuir')).toBeUndefined();
  await escolher('RUI DO ASFALTO');
  expect(screen.getByText(/RUI DO ASFALTO não pode dirigir agora: há uma pendência no cadastro/)).toBeTruthy();
  await escolher('JOSE DO VOLANTE');
  await tocar('Mandar para JOSE DO VOLANTE');
  expect(await screen.findByText('Esta Carga não cabe na agenda de quem dirige.')).toBeTruthy();
  expect(screen.getByRole('radio', { name: 'JOSE DO VOLANTE', checked: true })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('O que a conta não viu? (opcional)'), 'Ele já descansou.');
  await tocar('Pedir revisão');
  await waitFor(() => expect(enviado('atribuicao.pedir_revisao')).toEqual({ viagem: 'VIAGEM-1', motorista: 'M1', veiculo: 'V2', reboques: ['R1'], pedido: 'Ele já descansou.' }));
  await escolher('RUI DO ASFALTO');
  expect(screen.queryByText('Esta Carga não cabe na agenda de quem dirige.')).toBeNull();
});

it('de um Frete para o próximo, a escolha é sempre a da Viagem que está na tela', async () => {
  let soltar: () => void = () => {};
  await abrir({
    ...meus({ ...frete, viagem: 'Aguardando Motorista' }, antes), 'atribuicao.opcoes': (c: { viagem: string }) => (c.viagem === 'VIAGEM-1' ? esperando : { ...opcoes, viagem: 'VIAGEM-2' }), 'atribuicao.atribuir': conflito,
    'viagem.abrir': (c: { frete: string }) => (c.frete === 'F1' ? abriu('Aguardando Motorista') : new Promise((r) => (soltar = () => r({ agora: '', viagem: { ...viagem, name: 'VIAGEM-2', frete: 'F2', carga: 'C2' } })))),
  }, '/frete/atribuir?f=F1');
  await fireEvent.press(await screen.findByRole('link', { name: 'Atribuir o próximo Frete' }));
  await fireEvent.press(await screen.findByText(antes.rota));
  expect(await screen.findByLabelText('Abrindo o Frete')).toBeTruthy();
  expect(screen.queryByText('Quem dirige')).toBeNull();
  await act(async () => soltar());
  await escolher('JOSE DO VOLANTE');
  await tocar('Mandar para JOSE DO VOLANTE');
  await waitFor(() => expect(enviado('atribuicao.atribuir')).toMatchObject({ viagem: 'VIAGEM-2', motorista: 'M1' }));
});

it('na volta de Meus motoristas, quem aceitou o convite entra na lista e a escolha feita continua', async () => {
  let lista: unknown = opcoes;
  await abrir({ ...meus(frete), 'viagem.abrir': abriu(), 'atribuicao.opcoes': () => lista, 'motorista.da_frota': { motoristas: [], aviso: null, empresa: true } }, '/frete/atribuir?f=F1');
  await escolher('JOSE DO VOLANTE');
  await escolher('ABC1D23');
  await act(async () => router.push('/frete/motoristas'));
  lista = { ...opcoes, motoristas: [...opcoes.motoristas.filter((m) => m.name !== 'M2'), { name: 'M2', nome: 'ANA DO TRECHO', situacao: 'Ativo', aviso: null }] };
  await act(async () => router.back());
  expect(await screen.findByRole('radio', { name: 'ANA DO TRECHO' })).toBeTruthy();
  expect(screen.getByRole('radio', { name: 'JOSE DO VOLANTE', checked: true })).toBeTruthy();
  expect(screen.getByRole('radio', { name: 'ABC1D23', checked: true })).toBeTruthy();
});

it('sem os motoristas do servidor, a escolha deixa tentar de novo', async () => {
  await abrir({ ...meus(frete), 'viagem.abrir': abriu(), 'atribuicao.opcoes': new Error('Sem resposta do servidor.') }, '/frete/atribuir?f=F1');
  expect(await screen.findByText('Sem resposta do servidor.')).toBeTruthy();
  respostas['atribuicao.opcoes'] = opcoes;
  await tocar('Tentar de novo');
  expect(await screen.findByRole('radio', { name: 'JOSE DO VOLANTE' })).toBeTruthy();
});

it('o Frete com o repasse publicado não abre a escolha: leva ao repasse', async () => {
  await abrir({ ...meus(noMural), 'carga.ler': new Error('Só para o teste.') });
  expect(await screen.findByText('Repasse sem TAC')).toBeTruthy();
  expect(screen.queryByText('Escolha quem dirige')).toBeNull();
  expect(screen.queryByText('Nenhum Frete para atribuir')).toBeNull();
  expect(screen.getByText(/Para levar você mesmo, retire antes o repasse/)).toBeTruthy();
  await fireEvent.press(screen.getByText(noMural.rota));
  await waitFor(() => expect(screen).toHavePathnameWithParams('/frete/carga?c=C9'));
});

it('o Motorista aceitou: diz quem vai, com qual caminhão, e o CIOT', async () => {
  const ciot = { gerando: true, posso: true, quem_emite: [], pede_destinatario: false, faltam: [], recusado: null };
  await abrir({ ...meus(atribuida), 'viagem.abrir': abriu('Atribuída'), 'atribuicao.opcoes': { ...esperando, situacao: 'Atribuída', responder_ate: null, ciot } }, '/frete/atribuir?f=F4');
  expect(await screen.findByText('JOSE DO VOLANTE, com ABC1D23.')).toBeTruthy();
  expect(screen.getByText(/O app pediu o CIOT à ANTT/)).toBeTruthy();
  expect(screen.getByText('Abrir a Viagem')).toBeTruthy();
  await tocar('Trocar quem dirige');
  expect(await screen.findByRole('button', { name: 'Mandar para JOSE DO VOLANTE' })).toBeTruthy();
});

it('o Frete que já saiu, ou que não é de quem olha, não abre a escolha', async () => {
  await abrir({ ...meus(naEstrada), 'viagem.abrir': abriu('Em trânsito') }, '/frete/atribuir?f=F5');
  expect(await screen.findByText('Este Frete não espera quem dirige')).toBeTruthy();
  expect(screen.queryByText('Quem dirige')).toBeNull();
  expect(screen.getByText('Ver os Fretes a atribuir')).toBeTruthy();
});

it('no computador, os Fretes vêm em tabela, com o caminhão e o valor em colunas', async () => {
  mockLargura = 1280;
  await abrir(meus(frete, antes));
  for (const coluna of ['Trajeto', 'Coleta até', 'Valor do frete']) expect(await screen.findAllByText(coluna, { includeHiddenElements: true })).toHaveLength(1);
  const linha = within(screen.getByRole('link', { name: /^Goiânia\/GO para Araguari\/MG\. Coleta até 10\/01\/2099 14:00/ }));
  expect(linha.getByText('TST2B22')).toBeTruthy();
  expect(linha.getByText(/^R\$\s6\.000,00$/)).toBeTruthy();
});

it('a leitura que saiu antes de atribuir não volta por cima da resposta nova', async () => {
  let velha: () => void = () => {};
  let situacao = 'A atribuir';
  let lidas = 0;
  await abrir({
    'contratacao.meus': () => ({ fretes: [{ ...frete, viagem: situacao }], candidaturas: [] }), 'viagem.abrir': () => abriu(situacao), 'motorista.da_frota': { motoristas: [], aviso: null, empresa: true },
    'atribuicao.opcoes': () => (++lidas === 2 ? new Promise((r) => (velha = () => r(opcoes))) : situacao === 'A atribuir' ? opcoes : esperando),
    'atribuicao.atribuir': () => { situacao = 'Aguardando Motorista'; return esperando; },
  }, '/frete/atribuir?f=F1');
  await escolher('JOSE DO VOLANTE');
  await act(async () => router.push('/frete/motoristas'));
  await act(async () => router.back());
  expect(lidas).toBe(2);
  await tocar('Mandar para JOSE DO VOLANTE');
  expect(await screen.findByText(/JOSE DO VOLANTE tem até/)).toBeTruthy();
  await act(async () => velha());
  expect(screen.getByText(/JOSE DO VOLANTE tem até/)).toBeTruthy();
});

it('o Caminhoneiro com dois caminhões pode dirigir ele mesmo', async () => {
  await abrir({ ...meus(frete), 'viagem.abrir': { ...abriu(), viagem: { ...viagem, empresa: false } }, 'atribuicao.opcoes': { ...opcoes, eu_dirijo: true }, 'atribuicao.atribuir': { ...opcoes, eu_dirijo: true, situacao: 'Atribuída', atual: 'ZE DA ESTRADA' } }, '/frete/atribuir?f=F1');
  await escolher('Eu dirijo');
  await tocar('Eu dirijo esta Viagem');
  await waitFor(() => expect(enviado('atribuicao.atribuir')).toEqual({ viagem: 'VIAGEM-1', motorista: null, veiculo: 'V2', reboques: ['R1'] }));
  expect(await screen.findByText('ZE DA ESTRADA, com TST2B22.')).toBeTruthy();
});

it('o Frete que está sendo cancelado não pede quem dirige; Meus motoristas fica à mão mesmo sem Frete', async () => {
  respostas = { 'contratacao.meus': { fretes: [{ ...frete, situacao: 'Cancelamento pendente' }], candidaturas: [] } };
  await renderRouter('./src/app', { initialUrl: '/frete/atribuir' });
  expect(await screen.findByText('Nenhum Frete para atribuir')).toBeTruthy();
  expect(screen.queryByText('Escolha quem dirige')).toBeNull();
  expect(screen.getByRole('link', { name: 'Meus motoristas' })).toBeTruthy();
});
