import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

let mockLargura = 390;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({ __esModule: true, default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }) }));

// O `online` da janela é um EventTarget, como em viagem.test.tsx.
const janela = new EventTarget();
Object.assign(globalThis, { addEventListener: janela.addEventListener.bind(janela), removeEventListener: janela.removeEventListener.bind(janela) });

// Formato de rota.frete.contratacao (rota/frete/test_contratar.py). Valores FICTÍCIOS.
const carga = {
  name: 'CARGA-00001', empresa_nome: 'EMBARCADORA FICTICIA LTDA', modalidade: 'Aceite imediato', origem: 'Goiânia/GO', destino: 'São Paulo/SP',
  coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', tipo_carga: 'Carga Geral', eixos: 3, veiculo_exigido: 'Carreta 3 eixos',
  produto: 'Arroz em sacas', peso_kg: 25000, valor: 4400, valor_anuncio: 'R$ 4.400,00, mais IBS e CBS, se houver', distancia_km: 780, piso: 4400,
  situacao: 'Publicada', motivo_da_pausa: null, minha: false, paradas: [], ncm: '10063021', seguro_proprio: 0, quem_paga: 'Remetente',
  adiantamento: 1800, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10,
};
const perfil = { nome: 'ZE DA ESTRADA', tipo: 'Autônomo inscrito como MEI', documento: '11222333000181', rntrc: '12345678', seguro: false };
const condicoes = {
  tipo: 'Caminhoneiro', impedimento: null, pode_pedir_aviso: false, aviso_pedido: false, avisos: ['Falta a apólice do seguro da carga (RCTR-C e RC-DC).'],
  veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1D23', eixos: 3 }, { name: 'R1', tipo: 'Reboque', placa: 'REB1D23', eixos: 2 }],
  valor: 4400, ibs: 0, cbs: 0, total: 4400, adiantamento: 1800, prazo_dias_uteis: 10, forma_de_pagamento: 'PIX', candidatura: null,
};
const frete = {
  name: 'F1', carga: carga.name, situacao: 'Contratado', rota: 'Goiânia/GO para São Paulo/SP', lado: 'Contratado', coleta_inicio: carga.coleta_inicio,
  coleta_fim: carga.coleta_fim, contratante_nome: carga.empresa_nome, contratado: perfil, convite_vence_em: null, motivo_do_cancelamento: null,
  placas: 'ABC1D23, REB1D23', eixos: 5, valor: 4400, ibs: 0, cbs: 0, total: 4400, adiantamento: 1800, forma_de_pagamento: 'PIX', prazo_dias_uteis: 10,
  faltam: [], a_encerrar: [],
};
// O CIOT e o Vale-Pedágio do Frete fechado têm teste próprio (ciot.test.tsx).
const ciot = {
  situacao: 'Contratado', lado: 'Contratado', placas: frete.placas, faltam: [], quem_gera: 'Contratante', sou_eu: false, ciot: null, fim_sugerido: '2027-01-01',
  a_encerrar: [], valor: 4400, piso: 4400, falta_para_o_piso: 0, pode_desistir: false, vale_pedagio: { valor: 0 }, veiculos: [], veiculo: 'V1', reboques: [],
};
const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
beforeEach(() => {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const resposta = respostas[metodo] ?? {};
    return { json: async () => (resposta instanceof Error ? { _server_messages: JSON.stringify([JSON.stringify({ message: resposta.message })]) } : { message: resposta }) };
  }) as unknown as typeof fetch;
});
const abrir = async (r: Record<string, unknown>) => {
  respostas = { abrir: ciot, ...r };
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
};
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;

test('sem prazo, o pagamento é à vista, e não "em até 0 dias úteis"', async () => {
  const semPrazo = { prazo_dias_uteis: 0, adiantamento: 0 };
  await abrir({ ler: { ...carga, ...semPrazo, eixos: 5 }, da_carga: [], condicoes: { ...condicoes, ...semPrazo } });
  expect(await screen.findByText(/Como e quando recebe: PIX, à vista\. Sem adiantamento\.$/)).toBeTruthy();
  expect(screen.queryByText(/ 0 dias/)).toBeNull();
});

test('antes de aceitar vê pagamento, total e seguro, e aceita pelo valor que está na tela', async () => {
  await abrir({ ler: { ...carga, eixos: 5 }, da_carga: [], condicoes });
  expect(await screen.findByText(/Como e quando recebe: PIX, em até 10 dias úteis\. Adiantamento de R\$ 1\.800,00\.$/)).toBeTruthy();
  expect(screen.getByText(/Total previsto para você:.*R\$ 4\.400,00/)).toBeTruthy();
  expect(screen.getByText(/Falta a apólice/)).toBeTruthy();
  expect(screen.getByText(/A Carga pede 5 eixos .* tem 3\. No Aceite imediato só fecha/)).toBeTruthy();
  expect(screen.queryByLabelText(/Aceitar o Frete/)).toBeNull();
  await fireEvent.press(screen.getByLabelText('Reboque REB1D23'));
  expect(screen.queryByText(/A Carga pede 5 eixos/)).toBeNull();
  respostas = { ...respostas, ler: { ...carga, situacao: 'Contratada' }, da_carga: [frete], aceitar: frete };
  await fireEvent.press(screen.getByLabelText(/Aceitar o Frete por R\$ 4\.400,00/));
  expect(await screen.findByText('Frete contratado')).toBeTruthy();
  expect(enviado('aceitar')).toEqual({ carga: 'CARGA-00001', valor: 4400, veiculo: 'V1', reboques: ['R1'] });
});

test('quem também está na Empresa pede, e o Frete espera outro Gestor (#122)', async () => {
  const aviso = 'Você também está na equipe da Empresa desta Carga. O Frete fica marcado e não conta na Reputação. Outro Gestor dela precisa aprovar.';
  await abrir({ ler: carga, da_carga: [], condicoes: { ...condicoes, mesma_pessoa: aviso }, aceitar: { name: 'CAND-1', situacao: 'Enviada', aprovacao: true } });
  expect(await screen.findByText(aviso)).toBeTruthy();
  respostas = { ...respostas, condicoes: { ...condicoes, mesma_pessoa: aviso, candidatura: { name: 'CAND-1', situacao: 'Enviada', valor: 4400 } } };
  await fireEvent.press(screen.getByLabelText(/Aceitar o Frete/));
  expect(await screen.findByText('Pedido enviado. O Frete fecha quando outro Gestor da Empresa aprovar.')).toBeTruthy();
});

test('a Empresa vê no Aceite imediato o pedido de quem está dos dois lados (#122)', async () => {
  const candidato = { name: 'CAND-1', situacao: 'Enviada', eixos: 3, perfil, piso: 4400, abaixo_do_piso: false, mesma_pessoa: true, valor: 4400, ibs: 0, cbs: 0, total: 4400 };
  await abrir({ ler: { ...carga, minha: true }, da_carga: [], candidatos: [candidato], escolher: frete });
  expect(await screen.findByText(/a mesma pessoa está dos dois lados.*outro Gestor/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Contratar ZE DA ESTRADA'));
  expect(enviado('escolher')).toEqual({ candidatura: 'CAND-1' });
});

test('quem chega depois lê que a Carga não está mais disponível', async () => {
  await abrir({ ler: carga, da_carga: [], condicoes, aceitar: new Error('Esta Carga não está mais disponível.') });
  await fireEvent.press(await screen.findByLabelText(/Aceitar o Frete/));
  expect(await screen.findByText('Esta Carga não está mais disponível.')).toBeTruthy();
});

test('Autônomo (TAC) lê o motivo, não tem botão de aceitar e pede o aviso', async () => {
  const fechada = { ...condicoes, impedimento: 'Você entrou só com o CPF. Esse caminho ainda não abriu.', pode_pedir_aviso: true, veiculos: [] };
  await abrir({ ler: carga, da_carga: [], condicoes: fechada });
  expect(await screen.findByText(/ainda não abriu/)).toBeTruthy();
  expect(screen.queryByLabelText(/Aceitar o Frete/)).toBeNull();
  respostas = { ...respostas, condicoes: { ...fechada, aviso_pedido: true } };
  await fireEvent.press(screen.getByLabelText('Avisar quando abrir'));
  expect(await screen.findByText(/Avisaremos por e-mail/)).toBeTruthy();
  expect(chamadas.some((c) => c.metodo === 'pedir_aviso_da_cnta')).toBe(true);
});

test('a agenda bloqueia com o motivo, a pessoa pede revisão', async () => {
  const motivo = 'Esta Carga não cabe na sua agenda. O Frete de Goiânia/GO para São Paulo/SP pode terminar só em 29/12/2026 às 08:00.';
  const revisao = { situacao: 'Aberta', resposta: null, decidir_ate: '2026-12-28 10:00:00' };
  await abrir({ ler: carga, da_carga: [], condicoes: { ...condicoes, agenda: { motivo, revisao: null } } });
  expect(await screen.findByText(motivo)).toBeTruthy();
  expect(screen.queryByLabelText(/Aceitar o Frete/)).toBeNull();
  await fireEvent.changeText(screen.getByLabelText(/O que a conta não viu/), 'Entrego de manhã cedo');
  respostas = { ...respostas, condicoes: { ...condicoes, agenda: { motivo, revisao } } };
  await fireEvent.press(screen.getByLabelText('Pedir revisão'));
  expect(await screen.findByText(/vai conferir até .*A Carga não fica reservada\./)).toBeTruthy();
  expect(enviado('pedir_revisao')).toEqual({ carga: 'CARGA-00001', pedido: 'Entrego de manhã cedo', veiculo: 'V1', reboques: [] });
  expect(screen.queryByLabelText('Pedir revisão')).toBeNull();
});

test('a agenda é a do que está marcado: com o reboque bloqueia, e desmarcar volta o botão', async () => {
  const motivo = 'Esta Carga não cabe na sua agenda.';
  await abrir({ ler: carga, da_carga: [], condicoes });
  expect(await screen.findByLabelText(/Aceitar o Frete/)).toBeTruthy();
  respostas = { ...respostas, condicoes: { ...condicoes, agenda: { motivo, revisao: null } } };
  await fireEvent.press(screen.getByLabelText('Reboque REB1D23'));
  expect(await screen.findByText(motivo)).toBeTruthy();
  expect(enviado('condicoes')).toEqual({ carga: 'CARGA-00001', veiculo: null, reboques: ['R1'] });
  expect(screen.queryByLabelText(/Aceitar o Frete/)).toBeNull();
  respostas = { ...respostas, condicoes };
  await fireEvent.press(screen.getByLabelText('Reboque REB1D23'));
  expect(await screen.findByLabelText(/Aceitar o Frete/)).toBeTruthy();
});

test('revisão liberada mostra a resposta e volta o botão de aceitar', async () => {
  const revisao = { situacao: 'Liberada', resposta: 'A entrega terminou às 05:00.', decidir_ate: '2026-12-28 10:00:00' };
  await abrir({ ler: carga, da_carga: [], condicoes: { ...condicoes, agenda: { motivo: null, revisao } } });
  expect(await screen.findByText(/conferiu e liberou: A entrega terminou às 05:00\./)).toBeTruthy();
  expect(screen.getByLabelText(/Aceitar o Frete/)).toBeTruthy();
});

test('caminhão sem os eixos: informa ali mesmo e segue para a candidatura', async () => {
  const semEixos = { ...condicoes, veiculos: [{ ...condicoes.veiculos[0], eixos: 0 }] };
  await abrir({ ler: { ...carga, modalidade: 'Candidatura', eixos: 5 }, da_carga: [], condicoes: semEixos });
  await fireEvent.changeText(await screen.findByLabelText('Quantos eixos tem o ABC1D23?'), '3');
  expect(screen.queryByLabelText(/Candidatar-me/)).toBeNull();
  respostas = { ...respostas, condicoes, candidatar: { name: 'C1', situacao: 'Enviada', aviso: null } };
  await fireEvent.press(screen.getByLabelText('Salvar os eixos'));
  expect(await screen.findByText(/A Carga pede 5 eixos .* tem 3\.$/)).toBeTruthy(); // na Candidatura só avisa
  await fireEvent.press(await screen.findByLabelText('Candidatar-me por R$ 4.400,00'));
  expect(await screen.findByText(/Candidatura enviada/)).toBeTruthy();
  expect(enviado('salvar_veiculo')).toEqual({ nome: 'V1', eixos: 3 });
  expect(enviado('candidatar')).toEqual({ carga: 'CARGA-00001', valor: 4400, veiculo: 'V1', reboques: [] });
});

test('o convidado recusa e fica só o recado', async () => {
  await abrir({ ler: { ...carga, modalidade: 'Convite' }, da_carga: [{ ...frete, situacao: 'Convidado', convite_vence_em: '2026-12-29 08:00:00' }], condicoes });
  expect(await screen.findByText(/Responda até 29\/12\/2026 08:00/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Recusar o convite'));
  expect(await screen.findByText('Convite recusado.')).toBeTruthy();
  expect(enviado('responder')).toEqual({ frete: 'F1', aceita: 0 });
});

test('a Empresa compara os candidatos e contrata; quem ficou abaixo do piso não tem botão', async () => {
  const candidatos = [
    { name: 'C1', situacao: 'Enviada', eixos: 3, perfil, parado: { capacidade_kg: 27500, por_hora: 68.75, carencia_horas: 5 }, valor: 4400, ibs: 3.88, cbs: 433.66, total: 4837.54, piso: 4400, abaixo_do_piso: false },
    { name: 'C2', situacao: 'Enviada', eixos: 5, perfil: { ...perfil, nome: 'OUTRA' }, valor: 4400, ibs: null, cbs: null, total: null, piso: 6160, abaixo_do_piso: true },
  ];
  await abrir({ ler: { ...carga, modalidade: 'Candidatura', minha: true }, da_carga: [], candidatos });
  expect(await screen.findByText(/R\$ 4\.837,54 \(R\$ 4\.400,00, mais IBS de R\$ 3,88 e CBS de R\$ 433,66\)/)).toBeTruthy();
  expect(screen.getByText(/não pôde ser calculado agora/)).toBeTruthy();
  expect(screen.getByText(/Com 5 eixos, o piso da ANTT é R\$ 6\.160,00/)).toBeTruthy();
  expect(screen.getByText(/Leva 27,5 t\. Depois de 5 horas parado na coleta ou na entrega, cada hora custa R\$\s68,75/)).toBeTruthy();
  expect(screen.queryByLabelText('Contratar OUTRA')).toBeNull();
  await fireEvent.press(screen.getByLabelText('Contratar ZE DA ESTRADA'));
  await waitFor(() => expect(enviado('escolher')).toEqual({ candidatura: 'C1', capacidade_kg: 27500 }));
});

test('a Empresa convida pelo CPF ou CNPJ', async () => {
  await abrir({ ler: { ...carga, modalidade: 'Convite', minha: true, peso_kg: 20000, estadia: { valor_tonelada_hora: 2.5, carencia_horas: 5, desconto_horas: 5 } }, da_carga: [] });
  expect(await screen.findByText(/cada hora custa R\$ 2,50 por tonelada que o caminhão pode levar, mesmo com carga menor: pelo menos R\$ 50,00 por hora/)).toBeTruthy();
  await fireEvent.changeText(await screen.findByLabelText('CPF ou CNPJ de quem vai levar'), '11222333000181');
  respostas = { ...respostas, da_carga: [{ ...frete, lado: 'Contratante', situacao: 'Convidado', convite_vence_em: '2026-12-29 08:00:00' }] };
  await fireEvent.press(screen.getByLabelText('Convidar'));
  expect(await screen.findByText(/Convite enviado a ZE DA ESTRADA/)).toBeTruthy();
  expect(enviado('convidar')).toEqual({ carga: 'CARGA-00001', documento: '11222333000181' });
});

test('no celular, o piso e o pagamento vêm antes da decisão, e a frase da modalidade fica junto do botão (#127)', async () => {
  await abrir({ ler: carga, da_carga: [], condicoes });
  expect(await screen.findByLabelText('Aceitar o Frete por R$ 4.400,00')).toBeTruthy();
  const titulos = screen.getAllByRole('heading').map((h) => h.props.children);
  const lugar = (t: string) => titulos.indexOf(t);
  expect(lugar('Está no piso')).toBeGreaterThan(-1);
  expect(lugar('Está no piso')).toBeLessThan(lugar('Pagamento'));
  expect(lugar('Pagamento')).toBeLessThan(lugar('Antes de fechar, confira'));
  expect(screen.getByText('O primeiro que aceitar leva.')).toBeTruthy();
  expect(screen.queryByText('A Empresa escolhe entre os candidatos.')).toBeNull();
});

test('no computador, a decisão vem em cima do piso (#127)', async () => {
  mockLargura = 1280;
  await abrir({ ler: carga, da_carga: [], condicoes });
  await screen.findByLabelText(/Aceitar o Frete/);
  mockLargura = 390;
  const titulos = screen.getAllByRole('heading').map((h) => h.props.children);
  expect(titulos.indexOf('Antes de fechar, confira')).toBeLessThan(titulos.indexOf('Está no piso'));
});

test('quando a Carga deixa de estar aberta, o cartão muda de lugar no celular sem perder o que foi marcado (#127)', async () => {
  await abrir({ ler: carga, da_carga: [], condicoes });
  await fireEvent.press(await screen.findByLabelText('Reboque REB1D23'));
  respostas = { ...respostas, ler: { ...carga, situacao: 'Pausada', motivo_da_pausa: 'Pausada. (FICTÍCIO)' } };
  await act(async () => void janela.dispatchEvent(new Event('online')));
  expect(await screen.findByText('Pausada. (FICTÍCIO)')).toBeTruthy();
  const marcado = screen.getByLabelText('Reboque REB1D23').props;
  expect(marcado['aria-checked'] ?? marcado.accessibilityState?.checked).toBe(true);
});

test('na Candidatura, o botão diz o valor, e a frase diz que a Empresa escolhe (#127)', async () => {
  await abrir({ ler: { ...carga, modalidade: 'Candidatura' }, da_carga: [], condicoes });
  expect(await screen.findByLabelText('Candidatar-me por R$ 4.400,00')).toBeTruthy();
  expect(screen.getByText('A Empresa escolhe entre os candidatos.')).toBeTruthy();
  expect(screen.queryByText('O primeiro que aceitar leva.')).toBeNull();
});

test('o que impede aparece num aviso com ícone, e a frase da modalidade não fica sem o botão (#127)', async () => {
  await abrir({ ler: carga, da_carga: [], condicoes: { ...condicoes, impedimento: 'Falta a CNH. (FICTÍCIO)' } });
  expect(await screen.findByText('Falta a CNH. (FICTÍCIO)')).toBeTruthy();
  expect(screen.getByRole('status', { name: 'Falta a CNH. (FICTÍCIO)' }).props.accessible).toBe(true); // a caixa do Aviso, e não só a letra
  expect(screen.queryByText('O primeiro que aceitar leva.')).toBeNull();
});

test('quando o sinal volta, o "sem conexão" da decisão some e a decisão aparece (#127)', async () => {
  await abrir({ ler: carga, da_carga: [], condicoes });
  await screen.unmount();
  const comSinal = globalThis.fetch;
  globalThis.fetch = jest.fn(async (url: string, init: object) => {
    if (url.includes('contratacao')) throw new TypeError('Failed to fetch');
    return (comSinal as any)(url, init);
  }) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/frete/carga?c=CARGA-00001' });
  expect((await screen.findAllByText(/conexão|internet|sinal/i)).length).toBeTruthy();
  const avisos = screen.getAllByRole('alert').length;
  expect(avisos).toBeGreaterThan(0);
  expect(screen.queryByLabelText(/Aceitar o Frete/)).toBeNull();
  globalThis.fetch = comSinal;
  await act(async () => void janela.dispatchEvent(new Event('online')));
  expect(await screen.findByLabelText(/Aceitar o Frete/)).toBeTruthy();
  expect(screen.queryAllByRole('alert')).toEqual([]);
});

test('antes do aceite, mostra como a Empresa paga, só com números (#104)', async () => {
  await abrir({ ler: carga, da_carga: [], condicoes, historico: { minimo: 5, suficiente: true, fretes: 7, sem_atraso: 5, com_atraso: 1, divida: 1 } });
  expect(await screen.findByText(/Em 7 Fretes com o pagamento informado: 5 sem atraso, 1 com atraso e 1 com dívida confirmada/)).toBeTruthy();
});

test('antes do aceite, mostra a Reputação da Empresa (#120)', async () => {
  const reputacao = { lado: 'Contratante', minimo: 5, avaliacoes: 10, media: 4.2, criterios: { Espera: 3 }, concluidos: 12, cancelamentos: 1 };
  await abrir({ ler: { ...carga, reputacao }, da_carga: [], condicoes });
  expect(await screen.findByText(/4,2 de 5, em 10 avaliações. Espera: 3,0/)).toBeTruthy();
  expect(screen.getByText(/12 Fretes concluídos e 1 cancelamento com culpa/)).toBeTruthy();
});

test('a Transportadora vê todos os Fretes dela na Carga de vários caminhões e leva mais um, com o caminhão que está livre', async () => {
  const dela = { ...condicoes, tipo: 'Transportadora', veiculos: [...condicoes.veiculos, { name: 'V2', tipo: 'Tração', placa: 'DEF4G56', eixos: 3 }] };
  const varios = { ...carga, caminhoes: 3, situacao: 'Parcialmente contratada' };
  await abrir({ ler: varios, da_carga: [frete], condicoes: dela, aceitar: { name: 'F2' } });
  expect(await screen.findByText('Levar mais um caminhão desta Carga')).toBeTruthy();
  expect(screen.getAllByText('Frete contratado')).toHaveLength(1);
  expect(screen.queryByLabelText('Reboque REB1D23')).toBeNull(); // já vai no primeiro
  await fireEvent.press(screen.getByLabelText('Aceitar o Frete por R$ 4.400,00'));
  await waitFor(() => expect(enviado('aceitar')).toMatchObject({ carga: 'CARGA-00001', veiculo: 'V2' }));
});

test('dois Fretes fechados da mesma Transportadora aparecem os dois, e a Carga completa não oferece outro', async () => {
  await abrir({ ler: { ...carga, caminhoes: 2, situacao: 'Contratada' }, da_carga: [{ ...frete, name: 'F2', placas: 'DEF4G56' }, frete], condicoes });
  await waitFor(() => expect(screen.getAllByText('Frete contratado')).toHaveLength(2));
  expect(screen.queryByText('Levar mais um caminhão desta Carga')).toBeNull();
});

test('o convite para mais um caminhão aparece junto do Frete já fechado', async () => {
  const convite = { ...frete, name: 'F2', situacao: 'Convidado', placas: null, convite_vence_em: '2026-12-29 08:00:00' };
  await abrir({ ler: { ...carga, modalidade: 'Convite', caminhoes: 2, situacao: 'Parcialmente contratada' }, da_carga: [frete, convite], condicoes: { ...condicoes, tipo: 'Transportadora', veiculos: [{ name: 'V2', tipo: 'Tração', placa: 'DEF4G56', eixos: 3 }] }, responder: {} });
  expect(await screen.findByText('Você foi convidado')).toBeTruthy();
  expect(screen.getByText('Frete contratado')).toBeTruthy();
  await fireEvent.press(screen.getByLabelText(/Aceitar o convite/));
  await waitFor(() => expect(enviado('responder')).toMatchObject({ frete: 'F2', aceita: 1, veiculo: 'V2' }));
});

test('o Operador lê que o Gestor informa os eixos, e todos leem o piso do conjunto antes de aceitar', async () => {
  const semEixos = { ...condicoes, tipo: 'Transportadora', muda_os_eixos: false, veiculos: [{ ...condicoes.veiculos[0], eixos: 0 }] };
  await abrir({ ler: { ...carga, modalidade: 'Candidatura' }, da_carga: [], condicoes: semEixos });
  expect(await screen.findByText(/Peça ao Gestor para informar/)).toBeTruthy();
  expect(screen.queryByLabelText('Salvar os eixos')).toBeNull();
  await screen.unmount();
  const aviso = 'Com 5 eixos, o piso da ANTT é R$ 6.160,00, acima do valor da Carga. A Empresa só fecha com você se subir o valor.';
  await abrir({ ler: carga, da_carga: [], condicoes: { ...condicoes, abaixo_do_piso: aviso } });
  expect(await screen.findByText(aviso)).toBeTruthy();
});
