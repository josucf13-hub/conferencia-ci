import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// Formato de rota.frete.ciot (rota/frete/test_ciot.py). Valores FICTÍCIOS.
const carga = {
  name: 'CARGA-00001', empresa_nome: 'EMBARCADORA FICTICIA LTDA', modalidade: 'Aceite imediato', origem: 'Goiânia/GO', destino: 'São Paulo/SP',
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', tipo_carga: 'Carga Geral', eixos: 3, veiculo_exigido: 'Carreta 3 eixos',
  produto: 'Arroz em sacas', peso_kg: 25000, valor: 4400, valor_anuncio: 'R$ 4.400,00, mais IBS e CBS, se houver', distancia_km: 780, piso: 4400,
  situacao: 'Contratada', motivo_da_pausa: null, minha: false, paradas: [], ncm: '10063021', seguro_proprio: 0, quem_paga: 'Remetente',
  adiantamento: 1800, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10,
};
const frete = {
  name: 'F1', carga: carga.name, situacao: 'Contratado', rota: 'Goiânia/GO para São Paulo/SP', lado: 'Contratante', coleta_inicio: carga.coleta_inicio,
  coleta_fim: carga.coleta_fim, contratante_nome: carga.empresa_nome, convite_vence_em: null, motivo_do_cancelamento: null,
  contratado: { nome: 'ZE DA ESTRADA', tipo: 'Autônomo inscrito como MEI', documento: '11222333000181', rntrc: '12345678', seguro: false },
  placas: 'ABC1D23', eixos: 3, valor: 4400, ibs: 0, cbs: 0, total: 4400, adiantamento: 1800, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10,
  faltam: ['CIOT', 'Vale-Pedágio'], a_encerrar: [],
};
const tela = {
  name: 'F1', situacao: 'Contratado', lado: 'Contratante', placas: 'ABC1D23', eixos: 3, faltam: ['CIOT', 'Vale-Pedágio'], quem_gera: 'Contratante',
  sou_eu: true, ciot: null, fim_sugerido: '2027-01-01', documento: '11444777000161', a_encerrar: [], valor: 4400, piso: 4400, falta_para_o_piso: 0,
  pode_desistir: false, vale_pedagio: { tipo: null, fornecedor: null, comprovante: null, valor: 0 }, veiculos: [], veiculo: 'V1', reboques: [],
};
const ciot = { numero: '123456789012', documento: '11444777000161', placas: 'ABC1D23', gerado_por: 'Contratante', fim_previsto: '2027-01-01' };
const doTac = { ...tela, lado: 'Contratado', sou_eu: false, veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'TST2B22', eixos: 3 }, { name: 'R1', tipo: 'Reboque', placa: 'REB1D23', eixos: 2 }] };

const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
beforeEach(() => {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    return { json: async () => ({ message: respostas[metodo] ?? {} }) };
  }) as unknown as typeof fetch;
});
const mostrar = async (r: Record<string, unknown>, url = '/frete/carga?c=CARGA-00001') => {
  respostas = r;
  await renderRouter('./src/app', { initialUrl: url });
};
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;
const daEmpresa = { ler: { ...carga, minha: true }, da_carga: [frete] };
const doContratado = { ler: carga, da_carga: [{ ...frete, lado: 'Contratado' }] };

test('a Empresa digita o CIOT, com a data de fim sugerida, e o Vale-Pedágio', async () => {
  await mostrar({ ...daEmpresa, abrir: tela });
  expect(await screen.findByText(/Falta: CIOT e Vale-Pedágio/)).toBeTruthy();
  expect(screen.getByLabelText('Data de fim do CIOT (dia/mês/ano)').props.value).toBe('01/01/2027');
  await fireEvent.changeText(screen.getByLabelText('Número do CIOT (12 números)'), '123456789012');
  respostas = { ...respostas, registrar: { ...tela, ciot, faltam: ['Vale-Pedágio'] }, informar_pedagio: { ...tela, ciot, faltam: [] } };
  await fireEvent.press(screen.getByLabelText('Guardar o CIOT'));
  await waitFor(() => expect(enviado('registrar')).toEqual({ frete: 'F1', numero: '123456789012', placas: 'ABC1D23', documento: '11444777000161', fim: '2027-01-01' }));
  expect(await screen.findByText(/123456789012, do caminhão ABC1D23, até 01\/01\/2027/)).toBeTruthy();

  await fireEvent.changeText(screen.getByLabelText('CNPJ da fornecedora do Vale-Pedágio'), '11222333000181');
  await fireEvent.changeText(screen.getByLabelText('Número do comprovante'), '555');
  await fireEvent.changeText(screen.getByLabelText('Valor do Vale-Pedágio (R$)'), '210,50');
  await fireEvent.press(screen.getByLabelText('Guardar o Vale-Pedágio'));
  await waitFor(() => expect(enviado('informar_pedagio')).toEqual({ frete: 'F1', placas: 'ABC1D23', fornecedor: '11222333000181', comprovante: '555', valor: '210.50' }));
});

test('a Empresa declara a rota sem pedágio', async () => {
  await mostrar({ ...daEmpresa, abrir: tela, sem_pedagio: { ...tela, faltam: ['CIOT'], vale_pedagio: { ...tela.vale_pedagio, tipo: 'Rota sem pedágio' } } });
  await fireEvent.press(await screen.findByLabelText('A rota não tem pedágio'));
  expect(await screen.findByText(/Rota sem pedágio, declarada pela Empresa/)).toBeTruthy();
  expect(enviado('sem_pedagio')).toEqual({ frete: 'F1', placas: 'ABC1D23' });
});

test('abaixo do piso, a Empresa completa antes de digitar o CIOT', async () => {
  const abaixo = { ...tela, piso: 5180, falta_para_o_piso: 780 };
  await mostrar({ ...daEmpresa, abrir: abaixo, completar: { ...tela, valor: 5180, piso: 5180 } });
  expect(await screen.findByText(/O piso da ANTT agora é R\$ 5\.180,00.*Faltam R\$ 780,00/)).toBeTruthy();
  expect(screen.queryByLabelText('Guardar o CIOT')).toBeNull();
  await fireEvent.press(screen.getByLabelText(/Completar para R\$ 5\.180,00/));
  expect(await screen.findByLabelText('Guardar o CIOT')).toBeTruthy();
  expect(enviado('completar')).toEqual({ frete: 'F1', valor: 5180 });
});

test('o Caminhoneiro vê o que falta antes de carregar, sem formulário da Empresa', async () => {
  await mostrar({ ...doContratado, abrir: doTac });
  expect(await screen.findByText(/Falta: CIOT e Vale-Pedágio/)).toBeTruthy();
  expect(screen.getByText(/é o contratante que gera e digita o CIOT/)).toBeTruthy();
  expect(screen.getByText(/Não carregue sem ele/)).toBeTruthy();
  expect(screen.queryByLabelText('Guardar o CIOT')).toBeNull();
  expect(screen.queryByLabelText('Guardar o Vale-Pedágio')).toBeNull();
});

test('o Contratado troca o caminhão sabendo o que isso refaz', async () => {
  await mostrar({ ...doContratado, abrir: { ...doTac, ciot }, trocar_caminhao: { ...doTac, placas: 'TST2B22, REB1D23', piso: 6160, falta_para_o_piso: 1760 } });
  await fireEvent.press(await screen.findByLabelText('Trocar o caminhão'));
  expect(screen.getByText(/pede outro CIOT e outro Vale-Pedágio/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Reboque REB1D23'));
  await fireEvent.press(screen.getByLabelText('Confirmar a troca'));
  await waitFor(() => expect(enviado('trocar_caminhao')).toEqual({ frete: 'F1', veiculo: 'V1', reboques: ['R1'] }));
  expect(await screen.findByText(/A diferença veio da troca do caminhão/)).toBeTruthy();
  expect(screen.queryByLabelText('Desistir sem culpa')).toBeNull();
});

test('com a Viagem parada na estrada, troca o caminhão e pede os documentos do novo (#110)', async () => {
  const parada = { ...doTac, situacao: 'Em execução', parada: true, troca: null, faltam: [], ciot, vale_pedagio: { tipo: 'Informado', valor: 210, comprovante: '1', fornecedor: '2' } };
  await mostrar({ ...doContratado, abrir: parada, trocar_caminhao: { ...doTac, situacao: 'Em execução', parada: true, troca: 'Pedida', placas: 'TST2B22' } });
  await fireEvent.press(await screen.findByLabelText('Trocar o caminhão'));
  expect(screen.getByText(/encerra o MDF-e do caminhão que parou e emite outro. O CT-e continua o mesmo/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Confirmar a troca'));
  await waitFor(() => expect(enviado('trocar_caminhao')).toEqual({ frete: 'F1', veiculo: 'V1', reboques: [] }));
  expect(await screen.findByText(/é o contratante que gera e digita o CIOT. Sem ele, a carga não volta a andar/)).toBeTruthy();
  expect(screen.getByText(/A carga não volta a andar sem ele/)).toBeTruthy();
});

test('na troca, a Empresa digita o CIOT e o Vale-Pedágio do caminhão novo com a Viagem parada (#110)', async () => {
  await mostrar({ ...daEmpresa, abrir: { ...tela, situacao: 'Em execução', parada: true, troca: 'Pedida', placas: 'TST2B22' } });
  expect(await screen.findByLabelText('Guardar o CIOT')).toBeTruthy();
  expect(screen.getByText(/só volta a andar com o Vale-Pedágio do caminhão novo/)).toBeTruthy();
  expect(screen.queryByLabelText('Trocar o caminhão')).toBeNull();
});

test('a troca que não cabe na agenda mostra o motivo, guarda a escolha e pede a revisão', async () => {
  const agenda = { motivo: 'Esta Carga não cabe na sua agenda. (FICTÍCIO)', revisao: null };
  await mostrar({ ...doContratado, abrir: { ...doTac, ciot }, trocar_caminhao: { ...doTac, ciot, agenda } });
  await fireEvent.press(await screen.findByLabelText('Trocar o caminhão'));
  await fireEvent.press(screen.getByLabelText('Reboque REB1D23'));
  await fireEvent.press(screen.getByLabelText('Confirmar a troca'));
  expect(await screen.findByText(/não cabe na sua agenda/)).toBeTruthy();
  const revisao = { situacao: 'Aberta', resposta: null, decidir_ate: '2026-12-28 10:00:00' };
  respostas = { ...respostas, trocar_caminhao: { ...doTac, ciot, agenda: { ...agenda, revisao } } };
  await fireEvent.changeText(screen.getByLabelText(/O que a conta não viu/), 'Entrego antes');
  await fireEvent.press(screen.getByLabelText('Pedir revisão'));
  await waitFor(() => expect(enviado('pedir_revisao')).toEqual({ carga: 'CARGA-00001', pedido: 'Entrego antes', veiculo: 'V1', reboques: ['R1'] }));
  expect(await screen.findByText(/vai conferir até 28\/12\/2026 10:00/)).toBeTruthy();
  expect(screen.queryByText(/não fica reservada/)).toBeNull();
  expect(enviado('trocar_caminhao')).toEqual({ frete: 'F1', veiculo: 'V1', reboques: ['R1'] });
});

test('sem o complemento, o Contratado desiste sem culpa', async () => {
  await mostrar({ ...doContratado, abrir: { ...doTac, piso: 5180, falta_para_o_piso: 780, pode_desistir: true }, desistir: { ...doTac, situacao: 'Cancelado' } });
  await fireEvent.press(await screen.findByLabelText('Desistir sem culpa'));
  expect(await screen.findByText(/Você desistiu deste Frete, sem culpa/)).toBeTruthy();
});

test('na estrada, com a falta vinda da tabela, a saída sem culpa é o cancelamento', async () => {
  await mostrar({ ...doContratado, abrir: { ...doTac, situacao: 'Em execução', troca: 'Pedida', piso: 5180, falta_para_o_piso: 780, pode_desistir: true } });
  expect((await screen.findByText('Cancelar o Frete sem culpa')).props.href ?? true).toBeTruthy();
  expect(screen.queryByLabelText('Desistir sem culpa')).toBeNull();
  expect(screen.queryByText(/veio da troca do caminhão/)).toBeNull();
});

// Na volta, a tela acompanha o servidor sem regravar o velho nem apagar o que está digitado (#127).
const sairEVoltar = async (abrir: object) => {
  respostas = { ...respostas, abrir };
  const lidas = () => chamadas.filter((c) => c.metodo === 'abrir').length;
  const antes = lidas();
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  await waitFor(() => expect(lidas()).toBeGreaterThan(antes));
};
const numero = () => screen.getByLabelText('Número do CIOT (12 números)').props.value;

test('na volta com o formulário fechado, Corrigir o CIOT abre com o número novo, e não com o velho', async () => {
  const pronta = { ...tela, ciot, faltam: [], vale_pedagio: { ...tela.vale_pedagio, tipo: 'Rota sem pedágio' } };
  await mostrar({ ...daEmpresa, abrir: pronta });
  await screen.findByLabelText('Corrigir o CIOT');
  await sairEVoltar({ ...pronta, ciot: { ...ciot, numero: '999999999999', documento: '99888777000166', fim_previsto: '2027-01-05' } });
  expect(await screen.findByText(/999999999999, do caminhão ABC1D23/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Corrigir o CIOT'));
  expect(numero()).toBe('999999999999');
  respostas = { ...respostas, registrar: pronta };
  await fireEvent.press(screen.getByLabelText('Guardar o CIOT'));
  await waitFor(() => expect(enviado('registrar')).toEqual({ frete: 'F1', numero: '999999999999', documento: '99888777000166', placas: 'ABC1D23', fim: '2027-01-05' }));
});

test('na volta com o CIOT sendo digitado, só o que se lê muda', async () => {
  await mostrar({ ...daEmpresa, abrir: tela });
  await fireEvent.changeText(await screen.findByLabelText('Número do CIOT (12 números)'), '1234');
  await fireEvent.changeText(screen.getByLabelText('Número do comprovante'), '555');
  await sairEVoltar({ ...tela, fim_sugerido: '2027-01-09' });
  expect(await screen.findByText(/Sugerimos 09\/01\/2027/)).toBeTruthy();
  expect(numero()).toBe('1234');
  expect(screen.getByLabelText('Data de fim do CIOT (dia/mês/ano)').props.value).toBe('01/01/2027');
  expect(screen.getByLabelText('Número do comprovante').props.value).toBe('555');
});

test('na volta com Corrigir o CIOT aberto e mexido, o que foi digitado fica', async () => {
  await mostrar({ ...daEmpresa, abrir: { ...tela, ciot } });
  await fireEvent.press(await screen.findByLabelText('Corrigir o CIOT'));
  await fireEvent.changeText(screen.getByLabelText('Número do CIOT (12 números)'), '1234');
  await sairEVoltar({ ...tela, ciot: { ...ciot, numero: '999999999999' } });
  expect(await screen.findByText(/999999999999, do caminhão ABC1D23/)).toBeTruthy();
  expect(numero()).toBe('1234');
});

test('a leitura da volta que chega depois de guardar não traz o CIOT velho', async () => {
  await mostrar({ ...daEmpresa, abrir: tela });
  await fireEvent.changeText(await screen.findByLabelText('Número do CIOT (12 números)'), '999999999999');
  let chegar = () => {};
  const normal = globalThis.fetch as any;
  globalThis.fetch = jest.fn((url: string, init: object) => (url.includes('ciot.abrir') ? new Promise((ok) => (chegar = () => ok({ json: async () => ({ message: tela }) }))) : normal(url, init))) as unknown as typeof fetch;
  await act(async () => router.push('/frete/avisos'));
  await act(async () => router.back());
  respostas = { ...respostas, registrar: { ...tela, ciot: { ...ciot, numero: '999999999999' }, faltam: ['Vale-Pedágio'] } };
  await fireEvent.press(await screen.findByLabelText('Guardar o CIOT'));
  expect(await screen.findByText(/999999999999, do caminhão ABC1D23/)).toBeTruthy();
  await act(async () => chegar());
  expect(screen.getByText(/999999999999, do caminhão ABC1D23/)).toBeTruthy();
});

const doisCaminhoes = { ...doTac, ciot, veiculos: [...doTac.veiculos, { name: 'V2', tipo: 'Tração', placa: 'NOV0A00', eixos: 3 }] };
const marcados = (papel: 'radio' | 'checkbox') => screen.getAllByRole(papel).filter((x) => x.props['aria-checked'] ?? x.props.accessibilityState?.checked).map((x) => x.props['aria-label'] ?? x.props.accessibilityLabel);

test('na volta, Trocar o caminhão abre com o caminhão e os reboques de agora; aberto e mexido, a escolha fica', async () => {
  await mostrar({ ...doContratado, abrir: doisCaminhoes });
  await screen.findByLabelText('Trocar o caminhão');
  await sairEVoltar({ ...doisCaminhoes, veiculo: 'V2', reboques: ['R1'], placas: 'NOV0A00, REB1D23' });
  await fireEvent.press(await screen.findByLabelText('Trocar o caminhão'));
  expect(marcados('radio')).toEqual(['NOV0A00']);
  expect(marcados('checkbox')).toEqual(['Reboque REB1D23']);
  await fireEvent.press(screen.getByLabelText('Reboque REB1D23'));
  await sairEVoltar({ ...doisCaminhoes, veiculo: 'V1', reboques: ['R1'] });
  expect(marcados('radio')).toEqual(['NOV0A00']);
  expect(marcados('checkbox')).toEqual([]);
});

test('Meus Fretes mostra o que falta e o CIOT a encerrar até marcar', async () => {
  const estadias_a_emitir = [{ tipo: 'Entrega', valor: 150, emitir_ate: '2027-01-04 18:00:00', nota: 'NOTA-9' }, { tipo: 'Frete', valor: 780, emitir_ate: '2027-01-05 18:00:00', nota: 'NOTA-10' }];
  await mostrar({ meus: { fretes: [{ ...frete, a_encerrar: [ciot], estadias_a_emitir }], candidaturas: [] } }, '/frete/fretes');
  expect(await screen.findByText(/Falta emitir a Nota da Estadia na entrega, de R\$\s150,00, até 04\/01\/2027 18:00\./)).toBeTruthy(); // #106
  expect(screen.getByText(/Falta emitir a Nota do complemento do frete, de R\$\s780,00, até 05\/01\/2027 18:00\./)).toBeTruthy(); // A1
  expect(await screen.findByText(/Falta: CIOT e Vale-Pedágio/)).toBeTruthy();
  expect(screen.getByText(/CIOT 123456789012, do caminhão ABC1D23: a encerrar/)).toBeTruthy();
  respostas = { ...respostas, meus: { fretes: [frete], candidaturas: [] } };
  await fireEvent.press(screen.getByLabelText('Já encerrei ou cancelei o CIOT 123456789012'));
  await waitFor(() => expect(screen.queryByText(/a encerrar/)).toBeNull());
  expect(enviado('encerrei')).toEqual({ frete: 'F1', numero: '123456789012' });
});

// CIOT que o app gera (#113). Formato de rota.frete.ciot_gerado (rota/frete/test_ciot_gerado.py).
const app = { gerando: false, posso: true, quem_emite: [], pede_destinatario: true, faltam: [], recusado: null };
const daGrande = { ...tela, lado: 'Contratado', quem_gera: 'Contratado', app };

test('quem pode emitir gera o CIOT no app, com o CPF ou CNPJ de quem recebe, e vê que a ANTT ainda responde', async () => {
  await mostrar({ ...doContratado, abrir: daGrande, gerar: { ...daGrande, gerando: true, app: { ...app, gerando: true } } });
  await fireEvent.changeText(await screen.findByLabelText('CPF ou CNPJ de quem recebe a carga'), '11222333000181');
  expect(screen.queryByLabelText('Número do CIOT (12 números)')).toBeNull();
  await fireEvent.press(screen.getByLabelText('Gerar CIOT'));
  expect(await screen.findByText(/O app pediu o CIOT à ANTT/)).toBeTruthy();
  expect(enviado('gerar')).toEqual({ frete: 'F1', placas: 'ABC1D23', destinatario: '11222333000181' });
  expect(screen.queryByLabelText('Gerar CIOT')).toBeNull();

  respostas = { ...respostas, abrir: { ...daGrande, app: null, ciot: { ...ciot, gerado_por: 'Contratado', referencia: 'F1/ciot/1' }, faltam: [] } };
  expect(await screen.findByText(/123456789012, do caminhão ABC1D23/, {}, { timeout: 7000 })).toBeTruthy(); // a tela relê sozinha
  expect(screen.queryByLabelText('Corrigir o CIOT')).toBeNull();
}, 15000);

test('quem não pode emitir vê quem precisa gerar, e ainda pode digitar o que gerou fora do app', async () => {
  await mostrar({ ...doContratado, abrir: { ...daGrande, app: { ...app, posso: false, quem_emite: ['Gestor'] } } });
  expect(await screen.findByText(/Quem precisa gerar: Gestor/)).toBeTruthy();
  expect(screen.queryByLabelText('Gerar CIOT')).toBeNull();
  await fireEvent.press(screen.getByLabelText('Já gerei o CIOT fora do app'));
  expect(await screen.findByLabelText('Número do CIOT (12 números)')).toBeTruthy();
});

test('o CIOT do app que a ANTT não cancelou se encerra na tela, e o que espera o MDF-e não mostra o botão', async () => {
  const velho = { ...ciot, gerado_por: 'Contratado', referencia: 'F1/ciot/1', pendente: null, mdfe_aberto: false, motivo: 'A ANTT recusou cancelar: 221' };
  const segurado = { ...velho, numero: '210987654321', referencia: 'F1/ciot/2', mdfe_aberto: true };
  await mostrar({ ...doContratado, abrir: { ...daGrande, app: null, a_encerrar: [velho, segurado] }, encerrar: {} });
  expect(await screen.findByText(/A ANTT recusou cancelar: 221/)).toBeTruthy();
  expect(screen.queryByLabelText('Encerrar na ANTT o CIOT 210987654321')).toBeNull();
  await fireEvent.press(screen.getByLabelText('Encerrar na ANTT o CIOT 123456789012'));
  await waitFor(() => expect(enviado('encerrar')).toEqual({ frete: 'F1', referencia: 'F1/ciot/1' }));
});
