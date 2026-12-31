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
  await waitFor(() => expect(enviado('cancelar')).toEqual({ frete: 'F1', motivo: 'Carga cancelada' }));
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
  await mostrar({ abrir: { ...tela, na_estrada: true }, cancelar: pendente });
  await fireEvent.press(await screen.findByLabelText('Carga cancelada'));
  expect(screen.queryByLabelText('Cancelar o Frete')).toBeNull();
  await fireEvent.press(screen.getByLabelText('Vai para outro endereço'));
  await fireEvent.changeText(screen.getByLabelText('CEP do novo destino'), '38400-100');
  await fireEvent.press(screen.getByLabelText('Cancelar o Frete'));
  await fireEvent.press(screen.getByLabelText('Sim, cancelar'));
  await waitFor(() => expect(enviado('cancelar')).toEqual({ frete: 'F1', motivo: 'Carga cancelada', novo_destino: '38400100' }));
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
