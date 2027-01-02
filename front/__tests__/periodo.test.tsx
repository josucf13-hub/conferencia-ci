import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor, within } from 'expo-router/testing-library';

jest.mock('expo-crypto', () => ({ randomUUID: () => jest.requireActual('node:crypto').randomUUID() }));
jest.mock('../src/rascunho-guardado', () => ({ guardar: async () => {}, listar: async () => [], remover: async () => {}, apagarTudo: async () => {} }));

// Formatos de rota.frete.periodo (rota/frete/test_periodo.py). Valores FICTÍCIOS.
const perfil = { nome: 'JOÃO FICTÍCIO', tipo: 'Autônomo inscrito como MEI', documento: '11222333000181', rntrc: '12345678', seguro: false };
const contrato = {
  name: 'CP1', lado: 'Contratante', situacao: 'Ativo', motivo: null, ativo: true, contratante_nome: 'EMBARCADORA FICTICIA', contratado: perfil,
  inicio: '2026-12-26', fim: '2027-01-15', termina_em: '2027-01-15 23:59:59', aviso_dias: 3, aviso_de: null, veiculo_exigido: 'Truck 3 eixos', eixos_pedidos: 3,
  placas: 'ABC1D23', eixos: 3, troca_placas: null, troca_eixos: null, preco_por: 'Km', valor_km: 6, rotas: [], forma_de_pagamento: 'PIX', prazo_dias_uteis: 5, adiantamento: 40,
  termos: ['Trocar o caminhão precisa do aceite da Empresa.'], fretes: [{ name: 'F1', carga: 'CARGA-1', situacao: 'Contratado', valor: 4680, contratado_em: '2026-12-26 10:00:00' }],
};
const veiculos = [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23', eixos: 3 }, { name: 'V2', tipo: 'Tração', placa: 'DEF4G56', eixos: 3 }, { name: 'R1', tipo: 'Reboque', placa: 'REB1D23', eixos: 2 }];
const daEmpresa = (mudancas = {}) => ({ contratos: [{ ...contrato, ...mudancas }], veiculos: [], pode_propor: true });
const doTac = (mudancas = {}) => ({ contratos: [{ ...contrato, lado: 'Contratado', ...mudancas }], veiculos, pode_propor: false });
const carga = {
  name: 'CARGA-9', empresa_nome: 'EMBARCADORA FICTICIA', modalidade: 'Contrato por período', origem: 'Goiânia/GO', destino: 'São Paulo/SP', coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00',
  tipo_carga: 'Carga Geral', eixos: 3, veiculo_exigido: 'Truck 3 eixos', produto: 'Arroz', peso_kg: 12000, valor: 4680, valor_anuncio: 'R$ 4.680,00, mais IBS e CBS, se houver', distancia_km: 780, piso: 4400,
  situacao: 'Publicada', motivo_da_pausa: null, minha: true, paradas: [], ncm: '10063021', seguro_proprio: 0, quem_paga: 'Remetente', adiantamento: 1872, forma_de_pagamento: 'PIX', prazo_dias_uteis: 5,
};
const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
beforeEach(() => {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].replace('/api/method/', '').split('.').slice(-2).join('.');
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const pedida = respostas[metodo] ?? {};
    const r = await (typeof pedida === 'function' ? pedida() : pedida);
    return { json: async () => (r instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) } : { message: r }) };
  }) as unknown as typeof fetch;
});
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;
const abrir = (initialUrl: string) => renderRouter('./src/app', { initialUrl });
const apertar = async (name: string, role: 'button' | 'radio' | 'checkbox' = 'button') => fireEvent.press(await screen.findByRole(role, { name }));
/** Os botões de um contrato dizem de qual ele é, depois do texto que se vê. */
const noContrato = async (texto: string) => fireEvent.press(await screen.findByRole('button', { name: new RegExp(`^${texto}, contrato com `) }));

it('a Empresa propõe por rota, com as datas e o dinheiro no formato do servidor', async () => {
  respostas = { 'periodo.meus': { contratos: [], veiculos: [], pode_propor: true } };
  await abrir('/frete/contratos');
  expect(await screen.findByText('Você ainda não tem nenhum contrato por período')).toBeTruthy();
  const preencher = (rotulo: string, valor: string) => fireEvent.changeText(screen.getByLabelText(rotulo), valor);
  await preencher('CPF ou CNPJ de quem leva', '11222333000181');
  await preencher('Início (dd/mm/aaaa)', '28/12/2026');
  await preencher('Fim (dd/mm/aaaa)', '15/01/2027');
  await apertar('Rota', 'radio');
  expect(screen.queryByLabelText('Valor por km (R$)')).toBeNull();
  await preencher('Município da coleta (rota 1)', 'Goiânia');
  await preencher('UF da coleta (rota 1)', 'GO');
  await preencher('Município da entrega (rota 1)', 'São Paulo');
  await preencher('UF da entrega (rota 1)', 'SP');
  await preencher('Valor da Viagem em R$ (rota 1)', '5000,50');
  await apertar('Enviar a proposta');
  expect(await screen.findByText('Proposta enviada. Avisamos quando vier a resposta.')).toBeTruthy();
  expect(enviado('periodo.propor')).toMatchObject({
    documento: '11222333000181', inicio: '2026-12-28', fim: '2027-01-15', preco_por: 'Rota',
    rotas: [{ municipio_origem: 'Goiânia', uf_origem: 'GO', municipio_destino: 'São Paulo', uf_destino: 'SP', valor: '5000.50' }],
  });
});

it('o Contratado lê os termos e aceita com o caminhão que escolhe', async () => {
  respostas = { 'periodo.meus': doTac({ situacao: 'Proposto', ativo: false, placas: null, fretes: [] }) };
  await abrir('/frete/contratos');
  expect(await screen.findByText('Trocar o caminhão precisa do aceite da Empresa.')).toBeTruthy();
  expect(screen.queryByText('Propor um contrato')).toBeNull(); // quem propõe é a Empresa
  await apertar('DEF4G56', 'radio');
  await apertar('Reboque REB1D23', 'checkbox');
  await noContrato('Aceitar o contrato');
  await waitFor(() => expect(enviado('periodo.aceitar')).toEqual({ contrato: 'CP1', veiculo: 'V2', reboques: ['R1'] }));
});

it('encerrar antes mostra o aviso e só vai depois de confirmar', async () => {
  respostas = { 'periodo.meus': doTac() };
  await abrir('/frete/contratos');
  await noContrato('Encerrar antes do fim');
  expect(await screen.findByText(/termina 3 dias depois do aviso, sem multa\. Os Fretes já fechados vão até o fim/)).toBeTruthy();
  expect(enviado('periodo.encerrar')).toBeUndefined();
  respostas = { 'periodo.meus': doTac({ aviso_de: 'Contratado', termina_em: '2026-12-29 10:00:00' }) };
  await noContrato('Dar o aviso e encerrar');
  expect(await screen.findByText(/29\/12\/2026 10:00/)).toBeTruthy();
  expect(enviado('periodo.encerrar')).toEqual({ contrato: 'CP1', situacao: 'Ativo' });
  expect(screen.queryByRole('button', { name: /^Encerrar antes do fim/ })).toBeNull();
});

it('o Contratado pede a troca do caminhão, e a Empresa aceita o que está vendo', async () => {
  respostas = { 'periodo.meus': doTac() };
  await abrir('/frete/contratos');
  await noContrato('Pedir para trocar o caminhão');
  await apertar('DEF4G56', 'radio');
  await noContrato('Pedir a troca');
  await waitFor(() => expect(enviado('periodo.pedir_troca')).toEqual({ contrato: 'CP1', veiculo: 'V2', reboques: [] }));
});

it('a Empresa responde à troca e publica a Carga no contrato, sem pedir valor nem pagamento', async () => {
  respostas = { 'periodo.meus': daEmpresa({ troca_placas: 'DEF4G56', troca_eixos: 3, parado: { capacidade_kg: 30000, por_hora: 75, carencia_horas: 5 }, troca_parado: { capacidade_kg: 25000, por_hora: 62.5, carencia_horas: 5 } }), 'periodo.calcular_valor': { valor: 4680, adiantamento: 1872, explicacao: 'O contrato paga R$ 6,00 por km, e a Viagem tem 780 km.' }, 'periodo.publicar': { carga: 'CARGA-9', frete: null, motivo: 'Este Contratado não pode fechar Frete agora.' }, 'prioridade.entidades': [] };
  await abrir('/frete/contratos');
  expect(await screen.findByText(/Leva 30 t\. Depois de 5 horas parado.*R\$\s75/)).toBeTruthy();
  expect(screen.getByText(/Leva 25 t\. Depois de 5 horas parado.*R\$\s62,50/)).toBeTruthy(); // antes de aceitar
  await noContrato('Aceitar a troca');
  await waitFor(() => expect(enviado('periodo.responder_troca')).toEqual({ contrato: 'CP1', placas: 'DEF4G56', aceita: 1 }));
  await fireEvent.press(screen.getByText('Publicar uma Carga neste contrato'));
  expect(await screen.findByText(/O valor é o do contrato: o maior entre o preço combinado e o piso da ANTT/)).toBeTruthy();
  for (const rotulo of ['Valor do frete (R$)', 'Eixos do veículo', 'Adiantamento (R$)']) expect(screen.queryByLabelText(rotulo)).toBeNull();
  await fireEvent.changeText(screen.getByLabelText('Produto'), 'Arroz');
  await apertar('Ver o valor da Viagem');
  await apertar('Fechar o Frete pelo contrato');
  expect(await screen.findByText('Este Contratado não pode fechar Frete agora.')).toBeTruthy();
  expect(enviado('periodo.publicar')).toMatchObject({ contrato: 'CP1', produto: 'Arroz', quem_paga: 'Remetente' });
  expect(enviado('periodo.publicar')).not.toHaveProperty('valor');
});

it('com várias Paradas no preço por rota, a Empresa vê o valor e de onde ele vem antes de fechar', async () => {
  const explicacao = 'O contrato paga R$ 4.000,00 pela rota de Goiânia/GO para Campinas/SP. O piso da ANTT do caminho todo é maior, e o valor subiu até ele: R$ 4.049,50.';
  const rotas = [{ municipio_origem: 'Goiânia', uf_origem: 'GO', municipio_destino: 'Campinas', uf_destino: 'SP', valor: 4000 }];
  respostas = {
    'periodo.meus': daEmpresa({ preco_por: 'Rota', rotas }), 'prioridade.entidades': [], 'periodo.calcular_valor': new Error('O contrato não tem preço para a rota de Goiânia/GO para Uberlândia/MG.'),
    'periodo.publicar': { carga: 'CARGA-9', frete: 'F9', motivo: null },
  };
  await abrir('/frete/publicar?contrato=CP1');
  await apertar('Incluir outra entrega');
  await fireEvent.changeText(screen.getByLabelText('Peso (kg) para a entrega 1'), '10000');
  await fireEvent.changeText(screen.getByLabelText('Peso (kg) para a entrega 2'), '15000');
  expect(screen.queryByRole('button', { name: 'Fechar o Frete pelo contrato' })).toBeNull(); // sem o valor à vista, não fecha
  await apertar('Ver o valor da Viagem');
  expect(await screen.findByText('O contrato não tem preço para a rota de Goiânia/GO para Uberlândia/MG.')).toBeTruthy();
  expect(screen.getByText(/^O valor não foi calculado\./)).toBeTruthy();

  respostas['periodo.calcular_valor'] = { valor: 4049.5, adiantamento: 1619.8, explicacao };
  await apertar('Ver o valor da Viagem');
  expect(await screen.findByText(explicacao)).toBeTruthy();
  expect(screen.getByText(/^R\$\s4\.049,50$/)).toBeTruthy();
  expect(enviado('periodo.calcular_valor')).toMatchObject({ contrato: 'CP1', tipo_carga: 'Carga Geral', paradas: [{ tipo: 'Coleta' }, { tipo: 'Entrega' }, { tipo: 'Entrega' }] });
  expect(enviado('periodo.publicar')).toBeUndefined();

  await fireEvent.changeText(screen.getByLabelText('Município da entrega 2'), 'Santos'); // outra rota: a conta de antes não vale
  expect(screen.queryByText(explicacao)).toBeNull();
  await apertar('Ver o valor da Viagem');
  await apertar('Fechar o Frete pelo contrato');
  expect(await screen.findByText('Frete fechado')).toBeTruthy();
  expect(enviado('periodo.publicar')).toMatchObject({ contrato: 'CP1', divisao: [{ coleta: 1, entrega: 2, peso_kg: '10000' }, { coleta: 1, entrega: 3, peso_kg: '15000' }] });
});

it('quem leva lê, antes de aceitar, como o preço por rota vale com várias Paradas', async () => {
  const rotas = [{ municipio_origem: 'Goiânia', uf_origem: 'GO', municipio_destino: 'Campinas', uf_destino: 'SP', valor: 4000 }];
  const proposta = { situacao: 'Proposto', ativo: false, placas: null, fretes: [] };
  respostas = { 'periodo.meus': doTac({ ...proposta, preco_por: 'Rota', rotas }) };
  const { unmount } = await abrir('/frete/contratos');
  expect(await screen.findByText(/^Com várias Paradas, vale o preço da rota da primeira coleta até a última entrega\./)).toBeTruthy();
  await unmount();
  respostas = { 'periodo.meus': doTac(proposta) }; // por km, as Paradas já entram na conta
  await abrir('/frete/contratos');
  expect(await screen.findByText('Preço por km')).toBeTruthy();
  expect(screen.queryByText(/^Com várias Paradas/)).toBeNull();
});

it('sem contrato ativo a modalidade não aparece, e com ele a Empresa escolhe qual', async () => {
  respostas = { 'periodo.meus': daEmpresa({ ativo: false }), 'prioridade.entidades': [] };
  const { unmount } = await abrir('/frete/publicar');
  expect(await screen.findByRole('radio', { name: 'Convite' })).toBeTruthy();
  expect(screen.queryByRole('radio', { name: 'Contrato por período' })).toBeNull();
  await unmount();
  respostas = { 'periodo.meus': daEmpresa(), 'prioridade.entidades': [], 'periodo.calcular_valor': { valor: 4680, adiantamento: 1872, explicacao: 'R$ 6,00 por km.' }, 'periodo.publicar': { carga: 'CARGA-9', frete: 'F9', motivo: null } };
  await abrir('/frete/publicar');
  await apertar('Contrato por período', 'radio');
  await apertar('JOÃO FICTÍCIO, ABC1D23, até 15/01/2027', 'radio');
  await apertar('Ver o valor da Viagem');
  await apertar('Fechar o Frete pelo contrato');
  expect(await screen.findByText('Frete fechado')).toBeTruthy();
  expect(enviado('periodo.publicar')).toMatchObject({ contrato: 'CP1' });
});

it('no Transbordo o contrato não aparece: por ele, a Viagem parada não terminaria', async () => {
  respostas = {
    'periodo.meus': daEmpresa(), 'prioridade.entidades': ['ENTIDADE FICTICIA'],
    'ocorrencia.restante': { entrega: { tipo: 'Entrega', cep: '01000000', municipio: 'São Paulo', uf: 'SP', endereco: 'Av. Fictícia, 20', latitude: -23.55, longitude: -46.63, janela_inicio: '2026-12-31 08:00:00', janela_fim: '2027-01-01 08:00:00', tem_internet: 0 }, rota: 'Goiânia/GO para São Paulo/SP', impedimento: null },
  };
  await abrir('/frete/publicar?transbordo=O1');
  await waitFor(() => expect(screen.getByLabelText('Município da entrega').props.value).toBe('São Paulo'));
  expect(screen.queryByRole('radio', { name: 'Contrato por período' })).toBeNull();
});

it('a Carga do contrato que não fechou se fecha pelo Detalhe, e o valor dela não se muda à mão', async () => {
  respostas = { 'carga.ler': carga, 'contratacao.da_carga': [], 'periodo.fechar': { carga: 'CARGA-9', frete: null, motivo: 'Ainda não cabe.' } };
  await abrir('/frete/carga?c=CARGA-9');
  await apertar('Fechar pelo contrato');
  expect(await screen.findByText('Ainda não cabe.')).toBeTruthy();
  expect(enviado('periodo.fechar')).toEqual({ carga: 'CARGA-9' });
  expect(screen.queryByLabelText('Novo valor do frete (R$)')).toBeNull();
});

const naOrdem = () => screen.getAllByLabelText(/^Contrato com/).map((x) => x.props['aria-label']);
const com = (nome: string, mudancas = {}) => ({ ...contrato, name: `CP-${nome}`, lado: 'Contratado', contratante_nome: nome, ...mudancas });

it('a proposta que espera resposta vem primeiro, e os encerrados ficam recolhidos (#127)', async () => {
  respostas = {
    'periodo.meus': {
      contratos: [com('ATIVA'), com('ANTIGA', { situacao: 'Encerrado', ativo: false, motivo: 'Fim do período' }), com('NOVA', { situacao: 'Proposto', ativo: false, placas: null, fretes: [] })],
      veiculos, pode_propor: false,
    },
  };
  await abrir('/frete/contratos');
  await screen.findByLabelText('Contrato com NOVA de 26/12/2026 a 15/01/2027');
  expect(naOrdem()).toEqual(['Contrato com NOVA de 26/12/2026 a 15/01/2027', 'Contrato com ATIVA de 26/12/2026 a 15/01/2027']);
  await apertar('Encerrados (1)');
  expect(naOrdem()).toEqual(['Contrato com NOVA de 26/12/2026 a 15/01/2027', 'Contrato com ATIVA de 26/12/2026 a 15/01/2027', 'Contrato com ANTIGA de 26/12/2026 a 15/01/2027']);
  expect(screen.getByText('Fim do período.')).toBeTruthy();
});

it('com dois contratos, cada botão e cada link diz de qual contrato é', async () => {
  const segundo = { ...contrato, name: 'CP2', contratado: { ...perfil, nome: 'MARIA FICTÍCIA' }, fretes: [] };
  respostas = { 'periodo.meus': { contratos: [contrato, segundo], veiculos: [], pode_propor: true } };
  await abrir('/frete/contratos');
  await apertar('Encerrar antes do fim, contrato com MARIA FICTÍCIA de 26/12/2026 a 15/01/2027');
  expect(screen.getByRole('link', { name: 'Publicar uma Carga neste contrato, com JOÃO FICTÍCIO de 26/12/2026 a 15/01/2027' })).toBeTruthy();
  await apertar('Dar o aviso e encerrar, contrato com MARIA FICTÍCIA de 26/12/2026 a 15/01/2027');
  await waitFor(() => expect(enviado('periodo.encerrar')).toEqual({ contrato: 'CP2', situacao: 'Ativo' }));
});

it('a recusa aparece no contrato em que se tocou, e não em outro', async () => {
  respostas = {
    'periodo.meus': { contratos: [com('PRIMEIRA', { situacao: 'Proposto', ativo: false }), com('SEGUNDA', { situacao: 'Proposto', ativo: false })], veiculos, pode_propor: false },
    'periodo.encerrar': new Error('Este contrato já foi respondido ou terminou. Atualize a tela.'),
  };
  await abrir('/frete/contratos');
  await apertar('Recusar a proposta, contrato com SEGUNDA de 26/12/2026 a 15/01/2027');
  expect(await within(screen.getByLabelText('Contrato com SEGUNDA de 26/12/2026 a 15/01/2027')).findByText(/já foi respondido ou terminou/)).toBeTruthy();
  expect(screen.getAllByText(/já foi respondido ou terminou/)).toHaveLength(1);
});

it('enquanto busca, ela avisa; se falhar, tenta de novo; com o Frete desligado, só o aviso', async () => {
  let soltar = (_: unknown) => {};
  respostas = { 'periodo.meus': () => new Promise((pronto) => (soltar = pronto)) };
  const { unmount } = await abrir('/frete/contratos');
  expect(await screen.findByLabelText('Buscando os seus contratos')).toBeTruthy();
  await act(async () => soltar(new Error('O servidor não respondeu.')));
  respostas = { 'periodo.meus': daEmpresa() };
  await apertar('Tentar de novo');
  expect(await screen.findByLabelText('Contrato com JOÃO FICTÍCIO de 26/12/2026 a 15/01/2027')).toBeTruthy();
  await unmount();
  respostas = { 'periodo.meus': new Error('O Frete ainda não está aberto.') };
  await abrir('/frete/contratos');
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Tentar de novo' })).toBeNull();
});

it('ao voltar, os contratos são lidos de novo, e o que está digitado na proposta fica, mesmo com ela recolhida', async () => {
  respostas = { 'periodo.meus': { contratos: [], veiculos: [], pode_propor: true } };
  await abrir('/frete/contratos');
  await fireEvent.changeText(await screen.findByLabelText('Veículo exigido'), 'Truck');
  await apertar('Propor um contrato');
  expect(screen.queryByLabelText('Veículo exigido')).toBeNull();
  respostas = { 'periodo.meus': daEmpresa() };
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  expect(await screen.findByLabelText('Contrato com JOÃO FICTÍCIO de 26/12/2026 a 15/01/2027')).toBeTruthy();
  await apertar('Propor um contrato');
  expect(screen.getByLabelText('Veículo exigido').props.value).toBe('Truck');
});

it('o adiantamento quebrado sai com vírgula', async () => {
  respostas = { 'periodo.meus': daEmpresa({ situacao: 'Proposto', ativo: false, adiantamento: 12.5 }) };
  await abrir('/frete/contratos');
  expect(await screen.findByText('12,5% do valor')).toBeTruthy();
});
