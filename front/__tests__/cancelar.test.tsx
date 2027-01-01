import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

// Formato de rota.frete.cancelamento (rota/frete/test_cancelamento.py). Valores FICTÍCIOS.
const culpa = { 'Carga cancelada': 'Publicador', 'Força maior': 'Ninguém' };
const tela = { frete: 'F1', situacao: 'Contratado', lado: 'Contratante', rota: 'Goiânia/GO para São Paulo/SP', motivos: culpa, impedimento: null, cancelamento: null, a_encerrar: [], a_cancelar: [] };
const pedido = {
  lado: 'Contratante', motivo: 'Carga cancelada', culpa: 'Publicador', pedido_em: '2026-12-29 10:00:00', situacao: 'Com quem emite', acao: 'Cancelar',
  limite: '2026-12-29 22:00:00', o_que_falta: 'Quem emite abre a Nota e cancela o CT-e e o MDF-e, antes de o caminhão sair.', resposta: null, conta: null,
  espera_desde: '2026-12-29 07:00:00', espera_ate: '2026-12-29 09:00:00', espera_devolucao: 1, devolvida_em: null, estadias: [],
};
const pendente = { ...tela, situacao: 'Cancelamento pendente', motivos: {}, cancelamento: pedido };
const conta = { estado: 'Feita', ate_onde: 'o último ponto da localização', km: 390, km_total: 780, valor_do_frete: 6000, valor_do_trecho: 3000, piso_do_trecho: 2450, valor_devido: 3000, volta: { destino: 'Goiânia/GO', km: 380, valor: 2923.08, novo_destino: false } };
const cancelado = { ...tela, situacao: 'Cancelado', motivos: {}, cancelamento: { ...pedido, situacao: 'Concluído', acao: null, o_que_falta: null, conta } };
const previa = { conta, por_km: 7.69 };
const ciot = { numero: '123456789012', documento: '11444777000161', placas: 'ABC1D23', gerado_por: 'Contratante', fim_previsto: '2027-01-01' };

const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
beforeEach(() => {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const r = await respostas[metodo];
    if (r instanceof Error) return { json: async () => ({ _server_messages: JSON.stringify([JSON.stringify({ message: r.message })]) }) };
    return { json: async () => ({ message: r ?? {} }) };
  }) as unknown as typeof fetch;
});
const mostrar = async (r: Record<string, unknown>, url = '/frete/cancelar?f=F1') => {
  respostas = r;
  await renderRouter('./src/app', { initialUrl: url });
};
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;
const real = (texto: string) => new RegExp(texto.replace('$', '\\$').replace(/ /g, '\\s'));

test('cancela com um motivo da lista, sabendo de quem é a culpa, só depois de confirmar', async () => {
  await mostrar({ abrir: tela, cancelar: pendente });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  expect(screen.getByText('A culpa fica com a Empresa que publicou.')).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Força maior'));
  expect(screen.getByText('Este motivo não conta contra ninguém.')).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Carga cancelada'));
  await fireEvent.press(screen.getByLabelText('Cancelar o Frete'));
  expect(enviado('cancelar')).toBeUndefined();
  await fireEvent.press(screen.getByLabelText('Sim, cancelar'));
  await waitFor(() => expect(enviado('cancelar')).toEqual({ frete: 'F1', motivo: 'Carga cancelada', valor_visto: 0 }));
  expect(await screen.findByText(/29\/12\/2026 22:00/)).toBeTruthy(); // a hora limite
  expect(screen.getByText(/cancela o CT-e e o MDF-e/)).toBeTruthy();
  expect(screen.queryByLabelText('A mercadoria foi devolvida')).toBeNull(); // antes, os documentos
});

test('quem não pode cancelar lê o porquê e não vê motivos', async () => {
  await mostrar({ abrir: { ...tela, lado: 'Contratado', motivos: {}, impedimento: 'Você sai sem culpa a partir de 07:00 de 30/12/2026.' } });
  expect(await screen.findByText(/sai sem culpa a partir de 07:00/)).toBeTruthy();
  expect(screen.queryByRole('radiogroup')).toBeNull();
});

test('quem emite abre a Nota ou marca a NFS-e', async () => {
  const dele = { ...pendente, lado: 'Contratado', cancelamento: { ...pedido, situacao: 'Aberta', nota: 'NOTA-1', acao: 'Cancelar a NFS-e' } };
  await mostrar({ abrir: dele, cancelei_nfse: cancelado });
  expect(await screen.findByText('Abrir a Nota')).toBeTruthy();
  expect(screen.getByText(/plataforma já está com o caso/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Já cancelei a NFS-e'));
  await waitFor(() => expect(enviado('cancelei_nfse')).toEqual({ frete: 'F1' }));
});

test('cancelado com trecho feito mostra a conta, e a Empresa diz que a mercadoria voltou', async () => {
  await mostrar({ abrir: cancelado, devolvida: { ...cancelado, cancelamento: { ...cancelado.cancelamento, devolvida_em: '2026-12-30 09:00:00' } } });
  expect(await screen.findByText(/390 km de 780 km, até o último ponto da localização/)).toBeTruthy();
  expect(screen.getAllByText(real('R$ 3.000')).length).toBeGreaterThan(0);
  expect(screen.getByText(real('R$ 2.450'))).toBeTruthy();
  expect(screen.getByText(real('380 km até Goiânia/GO: R$ 2.923,08'))).toBeTruthy(); // por fora do trecho (#109)
  await fireEvent.press(screen.getByLabelText('A mercadoria foi devolvida'));
  expect(await screen.findByText(/30\/12\/2026 09:00/)).toBeTruthy();
  expect(screen.queryByLabelText('A mercadoria foi devolvida')).toBeNull();
});

test('em Meus Fretes, quem gerou o CIOT diz que cancelou ou que a ANTT recusou', async () => {
  const f = {
    name: 'F1', carga: 'C1', situacao: 'Cancelado', rota: tela.rota, lado: 'Contratante', coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00',
    contratante_nome: 'EMBARCADORA FICTICIA LTDA', contratado: { nome: 'ZE DA ESTRADA', tipo: 'Autônomo inscrito como MEI', documento: '1', seguro: false }, eixos: 3, valor: 4400,
    adiantamento: 1800, prazo_dias_uteis: 10, motivo_do_cancelamento: 'Carga cancelada', faltam: [], a_encerrar: [], a_cancelar: [ciot], cancelamento: true,
  };
  await mostrar({ meus: { fretes: [f, { ...f, name: 'F2', situacao: 'Contratado', a_cancelar: [], cancelamento: false }], candidaturas: [] } }, '/frete/fretes');
  expect(await screen.findByText('Ver o cancelamento')).toBeTruthy();
  expect(screen.getByText('Cancelar o Frete')).toBeTruthy();
  expect(screen.queryByText('Despesas da Viagem')).toBeNull();
  await fireEvent.press(screen.getByLabelText('A ANTT recusou cancelar o CIOT 123456789012'));
  await waitFor(() => expect(enviado('cancelei')).toEqual({ frete: 'F1', numero: '123456789012', recusou: 1 }));
  await fireEvent.press(screen.getByLabelText('Já cancelei o CIOT 123456789012'));
  await waitFor(() => expect(enviado('cancelei')).toEqual({ frete: 'F1', numero: '123456789012', recusou: 0 }));
});

test('24 horas sem carregar: a espera e a Estadia que a tabela dá aparecem para o acerto', async () => {
  const c = { ...cancelado.cancelamento, conta: null, espera_devolucao: 0, estadias: [{ tipo: 'Coleta', situacao: 'A acertar', valor: 1425, horas: 24 }] };
  await mostrar({ abrir: { ...cancelado, cancelamento: c } });
  expect(await screen.findByText(/Espera na coleta, registrada para o acerto.*29\/12\/2026 07:00/)).toBeTruthy();
  expect(screen.getByText(real('Estadia na coleta, 24 h parado: R$ 1.425'))).toBeTruthy();
});

const doOutro = { ...cancelado.cancelamento, culpa: 'Contratado', motivo: 'Veículo indisponível' }; // a Empresa cancelou
test('quem ficou com a culpa posta pelo outro lado vai contestar na Reputação (#120)', async () => {
  await mostrar({ abrir: { ...cancelado, lado: 'Contratado', cancelamento: doOutro } });
  expect(await screen.findByText('Ver ou contestar em Reputação')).toBeTruthy();
});
test('quem pôs a culpa no outro lado, ou em si mesmo, não vê o caminho da contestação (#120)', async () => {
  await mostrar({ abrir: { ...cancelado, cancelamento: doOutro } });
  expect(await screen.findByText(/Veículo indisponível/)).toBeTruthy();
  expect(screen.queryByText('Ver ou contestar em Reputação')).toBeNull();
});

test('com a mercadoria na estrada, a Empresa diz para onde ela vai antes de cancelar (#109)', async () => {
  await mostrar({ abrir: { ...tela, na_estrada: true }, conferir: previa, cancelar: pendente });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  expect(screen.queryByLabelText('Cancelar o Frete')).toBeNull();
  await fireEvent.press(screen.getByLabelText('Vai para outro endereço'));
  await fireEvent.changeText(screen.getByLabelText('CEP do novo destino'), '38400-100');
  await fireEvent.press(await screen.findByLabelText('Cancelar o Frete'));
  expect(chamadas.filter((c) => c.metodo === 'conferir').map((c) => c.corpo)).toEqual([{ frete: 'F1', novo_destino: '38400100' }]); // só com o CEP inteiro
  await fireEvent.press(screen.getByLabelText('Sim, cancelar'));
  await waitFor(() => expect(enviado('cancelar')).toEqual({ frete: 'F1', motivo: 'Carga cancelada', novo_destino: '38400100', valor_visto: 5923.08 }));
});

test('com a mercadoria na estrada, a Empresa lê a conta do trecho e da volta antes do botão', async () => {
  await mostrar({ abrir: { ...tela, na_estrada: true }, conferir: previa });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  await fireEvent.press(screen.getByLabelText('Volta para a coleta'));
  expect(await screen.findByText(real('390 km, até o último ponto da localização: R$ 3.000,00'))).toBeTruthy();
  expect(screen.getByText(real('380 km até Goiânia/GO: R$ 2.923,08'))).toBeTruthy();
  expect(screen.getByText(real('R$ 5.923,08'))).toBeTruthy();
  expect(screen.getByLabelText('Cancelar o Frete')).toBeTruthy();
});

test('sem saber onde o caminhão está, a Empresa lê quanto custa cada km da volta', async () => {
  await mostrar({ abrir: { ...tela, na_estrada: true }, conferir: { conta: null, por_km: 7.69 } });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  await fireEvent.press(screen.getByLabelText('Volta para a coleta'));
  expect(await screen.findByText(real('R$ 7,69 por km'))).toBeTruthy();
  expect(screen.getByLabelText('Cancelar o Frete')).toBeTruthy();
});

test('CEP que não existe: o motivo aparece ao lado do botão, e não dá para cancelar com ele', async () => {
  await mostrar({ abrir: { ...tela, na_estrada: true }, conferir: new Error('Não achamos o CEP 99999-999.') });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  await fireEvent.press(screen.getByLabelText('Vai para outro endereço'));
  await fireEvent.changeText(screen.getByLabelText('CEP do novo destino'), '99999-999');
  expect(await screen.findByText('Não achamos o CEP 99999-999.')).toBeTruthy();
  expect(screen.queryByLabelText('Cancelar o Frete')).toBeNull();
});

const posicao = (texto: RegExp) => JSON.stringify(screen.toJSON()).search(texto);

test('antes do botão, diz inteiro quem paga o quê e o que acontece depois', async () => {
  await mostrar({ abrir: { ...tela, na_estrada: true } });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  await fireEvent.press(screen.getByLabelText('Volta para a coleta'));
  expect(screen.getByRole('heading', { name: 'Quem paga o quê' })).toBeTruthy();
  expect(screen.getByText(/Não há multa no app\. O adiantamento já pago e o trecho já feito ficam para vocês acertarem/)).toBeTruthy();
  expect(screen.getByText(/Paga também a volta ou o novo destino, por fora do valor do Frete/)).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'O que acontece depois' })).toBeTruthy();
  expect(screen.getByText(/só cai depois de resolvidos os documentos.*Se eles não forem resolvidos a tempo, a plataforma decide/)).toBeTruthy();
  expect(screen.getByText(/a Carga só pode ir com outro caminhão depois da devolução/)).toBeTruthy();
  expect(posicao(/O que acontece depois/)).toBeLessThan(posicao(/"accessibilityLabel":"Cancelar o Frete"/));
});

const sairEVoltar = async (r: Record<string, unknown>) => {
  await act(async () => router.push('/frete/fretes'));
  Object.assign(respostas, r);
  await act(async () => router.back());
};

test('ao voltar para a tela lê de novo: o motivo escolhido fica, menos o que não vale mais', async () => {
  await mostrar({ abrir: tela, meus: { fretes: [], candidaturas: [] } });
  await fireEvent.press(await screen.findByLabelText('Força maior'));
  await fireEvent.press(screen.getByLabelText('Cancelar o Frete'));
  await sairEVoltar({ abrir: { ...tela, situacao: 'Em execução' } });
  expect(await screen.findByText('Em execução')).toBeTruthy();
  expect(screen.getByRole('radio', { name: 'Força maior', checked: true })).toBeTruthy();
  await sairEVoltar({ abrir: { ...tela, motivos: { 'Carga cancelada': 'Publicador' } } });
  await waitFor(() => expect(screen.queryByRole('radio', { name: 'Força maior' })).toBeNull());
  expect(screen.queryByLabelText('Sim, cancelar')).toBeNull();
  expect(enviado('cancelar')).toBeUndefined();
});

test('a leitura que ficou para trás não desfaz o cancelamento na tela', async () => {
  await mostrar({ abrir: tela, cancelar: pendente, meus: { fretes: [], candidaturas: [] } });
  await screen.findByLabelText('Força maior');
  let chegou = (_: unknown) => {};
  await sairEVoltar({ abrir: new Promise((ok) => { chegou = ok; }) });
  await fireEvent.press(screen.getByLabelText('Força maior'));
  await fireEvent.press(screen.getByLabelText('Cancelar o Frete'));
  await fireEvent.press(screen.getByLabelText('Sim, cancelar'));
  expect(await screen.findByText('Cancelamento do Frete')).toBeTruthy();
  await act(async () => chegou(tela));
  expect(screen.getByText('Cancelamento do Frete')).toBeTruthy();
});

test('não abriu: diz o porquê e tenta de novo; com o Frete desligado, só o aviso', async () => {
  await mostrar({ abrir: new Error('O servidor não respondeu.') });
  respostas.abrir = tela;
  await fireEvent.press(await screen.findByRole('button', { name: 'Tentar de novo' }));
  expect(await screen.findByLabelText('Força maior')).toBeTruthy();
  await mostrar({ abrir: new Error('O Frete ainda não está aberto.') });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryAllByRole('link')).toEqual([]);
  expect(screen.queryAllByRole('button')).toEqual([]);
});

const vazio = { estado: 'Feita', vazio: true, km: 120, ate_onde: 'a coleta', saiu_de: null, valor_dos_km: 1786.18, parte_fixa: 680.19, valor_devido: 2466.37, valor_do_frete: 4500 };

test('com o caminhão a caminho da coleta, a Empresa vê a ida e a volta antes de cancelar', async () => {
  await mostrar({ abrir: { ...tela, deve_o_vazio: true }, conferir: { conta: vazio, por_km: null }, cancelar: pendente });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  expect(await screen.findByText(real('120 km de ida e 120 km de volta: R$ 1.786,18'))).toBeTruthy();
  expect(screen.getByText(real('R$ 680,19'))).toBeTruthy();
  expect(screen.getByText(real('R$ 2.466,37'))).toBeTruthy();
  expect(screen.queryByText(/Este é o máximo/)).toBeNull();
  await fireEvent.press(screen.getByLabelText('Cancelar o Frete'));
  await fireEvent.press(screen.getByLabelText('Sim, cancelar'));
  await waitFor(() => expect(enviado('cancelar')).toEqual({ frete: 'F1', motivo: 'Carga cancelada', valor_visto: 2466.37 }));
});

test('antes do Cheguei a Empresa vê o máximo, e o teto do valor do Frete aparece na conta da ida e da volta', async () => {
  await mostrar({ abrir: { ...tela, deve_o_vazio: true }, conferir: { conta: { ...vazio, ate_onde: null, valor_devido: 2000 }, por_km: null } });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  expect(await screen.findByText(/Este é o máximo/)).toBeTruthy();
  expect(screen.getByText(real('até R$ 2.000,00'))).toBeTruthy();
  expect(screen.getByText(/vale o valor do Frete/)).toBeTruthy();
});

test('o valor mudou enquanto a Empresa decidia: ela lê o motivo e a conta nova, e confirma de novo', async () => {
  await mostrar({ abrir: { ...tela, deve_o_vazio: true }, conferir: { conta: { ...vazio, ate_onde: null, parte_fixa: 0, valor_dos_km: 500, valor_devido: 500 }, por_km: null }, cancelar: new Error('O valor mudou enquanto você decidia. Veja a conta nova e confirme de novo.') });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  expect(await screen.findByText(/depende de onde o caminhão estava e só passa disto se a plataforma decidir um recurso/)).toBeTruthy();
  await fireEvent.press(await screen.findByLabelText('Cancelar o Frete'));
  respostas.abrir = { ...(respostas.abrir as object) }; // cada resposta do servidor é um objeto novo
  respostas.conferir = { conta: { ...vazio, ate_onde: null, parte_fixa: 0, valor_dos_km: 900, valor_devido: 900 }, por_km: null };
  await fireEvent.press(screen.getByLabelText('Sim, cancelar'));
  expect(await screen.findByText(real('até R$ 900,00'))).toBeTruthy();
  expect(screen.getByText(/O valor mudou enquanto você decidia/)).toBeTruthy();
  respostas.cancelar = pendente;
  await fireEvent.press(screen.getByLabelText('Cancelar o Frete'));
  await fireEvent.press(screen.getByLabelText('Sim, cancelar'));
  await waitFor(() => expect(enviado('cancelar').valor_visto).toBe(900));
});

test('parado 24 horas em outra coleta, com parte da carga, a tela diz que o valor se combina', async () => {
  await mostrar({ abrir: { ...tela, na_estrada: true }, conferir: { conta: { estado: 'Sem local' }, por_km: null }, cancelar: pendente });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  await fireEvent.press(screen.getByLabelText('Volta para a coleta'));
  expect(await screen.findByText(/parado em outra coleta, já com parte da carga/)).toBeTruthy();
  await fireEvent.press(screen.getByLabelText('Cancelar o Frete'));
  await fireEvent.press(screen.getByLabelText('Sim, cancelar'));
  await waitFor(() => expect(enviado('cancelar')).toEqual({ frete: 'F1', motivo: 'Carga cancelada' }));
});

test('sem saber de onde o caminhão saiu, a tela diz que os km se combinam', async () => {
  await mostrar({ abrir: { ...tela, deve_o_vazio: true }, conferir: { conta: { estado: 'Sem local', vazio: true }, por_km: null } });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  expect(await screen.findByText(/não sabe de onde o caminhão saiu/)).toBeTruthy();
});

test('depois das 24 horas a Empresa recorre do valor da ida e da volta', async () => {
  const c = { ...pedido, lado: 'Contratado', motivo: '24 horas sem carregar', culpa: 'Ninguém', situacao: 'Concluído', acao: null, o_que_falta: null, conta: vazio };
  await mostrar({ abrir: { ...tela, situacao: 'Cancelado', motivos: {}, cancelamento: c, recurso: { pode: true, ate: '2026-12-31 10:00:00', da_empresa: true, pedido: null } }, recorrer: {} });
  expect(await screen.findByText('Ida até a coleta e volta')).toBeTruthy();
  expect(screen.getByText(/esperou 24 horas sem ser carregado/)).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('O que não está certo'), 'A doca chamou.');
  await fireEvent.press(screen.getByLabelText('Recorrer'));
  await waitFor(() => expect(enviado('recorrer')).toEqual({ frete: 'F1', motivo: 'A doca chamou.' }));
});

test('com o recurso de quem leva aberto, a Empresa lê o que ele escreveu e ainda recorre da cidade', async () => {
  const c = { ...pedido, situacao: 'Concluído', acao: null, o_que_falta: null, conta: vazio };
  const doOutro = { situacao: 'Aberta', motivo: 'Rodei mais.', pedido_em: '2026-12-30 10:00:00', decidir_ate: '2026-12-30 14:00:00', valor_antes: 1200, valor_devido: 1200, volta_antes: 0, valor_da_volta: 0 };
  await mostrar({ abrir: { ...tela, situacao: 'Cancelado', motivos: {}, cancelamento: c, recurso: { pode: true, ate: '2026-12-31 10:00:00', da_empresa: true, pela_cidade: true, pedido: null, do_outro: doOutro } }, recorrer: {} });
  expect(await screen.findByText('Rodei mais.')).toBeTruthy();
  expect(screen.getByText('O que quem levou escreveu')).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('O que não está certo'), 'Ele estava em Anápolis.');
  await fireEvent.press(screen.getByLabelText('Recorrer'));
  await waitFor(() => expect(enviado('recorrer')).toEqual({ frete: 'F1', motivo: 'Ele estava em Anápolis.' }));
});

test('do Frete cancelado depois de sair, o Caminhoneiro ainda chega às despesas da Viagem', async () => {
  const f = {
    name: 'F1', carga: 'C1', situacao: 'Cancelado', rota: tela.rota, lado: 'Contratado', coleta_inicio: '2026-12-30 08:00:00', coleta_fim: '2026-12-30 18:00:00', despesas_de: 'V1',
    contratante_nome: 'EMBARCADORA FICTICIA LTDA', contratado: { nome: 'ZE DA ESTRADA', tipo: 'Autônomo inscrito como MEI', documento: '1', seguro: false }, eixos: 3, valor: 4400,
    adiantamento: 1800, prazo_dias_uteis: 10, motivo_do_cancelamento: 'Carga cancelada', faltam: [], a_encerrar: [], a_cancelar: [], cancelamento: true,
  };
  await mostrar({ meus: { fretes: [f], candidaturas: [] } }, '/frete/fretes');
  await fireEvent.press(await screen.findByRole('button', { name: 'Terminados (1)' }));
  expect((await screen.findByRole('link', { name: `Despesas da Viagem, ${tela.rota}` })).props.href).toBe('/frete/despesas?v=V1&f=F1');
});

test('a conta decidida no recurso sem saber onde o caminhão parou não escreve km nem "null"', async () => {
  const semLocal = { ...conta, ate_onde: null, km: 0, valor_devido: 1500 };
  await mostrar({ abrir: { ...cancelado, cancelamento: { ...cancelado.cancelamento, conta: semLocal } } });
  expect(await screen.findByText(/o valor devido é o que a plataforma decidiu no recurso/)).toBeTruthy();
  expect(screen.getAllByText(real('R$ 1.500')).length).toBeGreaterThan(0);
  expect(screen.queryByText(/null|Rodado/)).toBeNull();
});

test('a Empresa cancelou antes do Cheguei: quem leva diz em que cidade estava, e a conta mostra de onde veio o dado', async () => {
  const conta = { estado: 'A fazer', vazio: true, falta_a_cidade: true };
  const c = { ...pedido, lado: 'Contratante', situacao: 'Concluído', acao: null, o_que_falta: null, conta };
  const doContratado = { ...tela, lado: 'Contratado', situacao: 'Cancelado', motivos: {}, cancelamento: c };
  await mostrar({ abrir: doContratado, dizer_onde: { ...doContratado, cancelamento: { ...c, conta: { ...vazio, parte_fixa: 0, ate_onde: 'ANAPOLIS/GO' } } } });
  expect(await screen.findByText(/Em que cidade o caminhão estava/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Informar a cidade' })).toBeNull();
  await fireEvent.changeText(screen.getByLabelText(/^Cidade em que o caminhão estava/), 'Anápolis');
  await fireEvent.press(await screen.findByRole('button', { name: 'Informar a cidade' }));
  await waitFor(() => expect(enviado('dizer_onde')).toEqual({ frete: 'F1', municipio: 'Anápolis', uf: 'GO' }));
  expect(await screen.findByText('Estava em ANAPOLIS/GO, pelo que quem leva a carga informou.')).toBeTruthy();
});

test('a Empresa não responde a cidade: a tela dela diz o que falta', async () => {
  const c = { ...pedido, lado: 'Contratante', situacao: 'Concluído', acao: null, o_que_falta: null, conta: { estado: 'A fazer', vazio: true, falta_a_cidade: true } };
  await mostrar({ abrir: { ...tela, situacao: 'Cancelado', motivos: {}, cancelamento: c } });
  expect(await screen.findByText(/Falta quem leva a carga dizer em que cidade/)).toBeTruthy();
  expect(screen.queryByLabelText(/^Cidade em que o caminhão estava/)).toBeNull();
});
