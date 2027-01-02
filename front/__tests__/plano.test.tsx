import { Linking } from 'react-native';
import { fireEvent, renderRouter, screen } from 'expo-router/testing-library';

// O servidor é a fronteira: respostas no formato de rota.nucleo.plano.meu_plano (rota/emissor/test_plano.py).
// Valores fictícios.
const emTeste = {
  mostrar: true, ligada: true, gestor: true, situacao: 'Em teste', teste_ate: '2027-01-06', ciclo: null, valor: null,
  mensal: 11.11, anual: 119.99, veiculos: 1, fixo: false, bloqueio: null, link: null, devolucao_ate: null, cobrancas: [],
};
const assinada = {
  ...emTeste, situacao: 'Assinada', ciclo: 'Mensal', valor: 11.11, link: 'https://www.asaas.com/i/ficticio',
  devolucao_ate: '2026-12-30 10:00:00',
  cobrancas: [
    { vencimento: '2027-01-07', valor: 11.11, situacao: 'Pendente', link: 'https://www.asaas.com/i/ficticio', devolucao_link: null },
  ],
};

let chamadas: { url: string; corpo?: unknown }[] = [];
function servidor(...respostas: unknown[]) {
  chamadas = [];
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    return { json: async () => ({ message: await respostas.shift() }) };
  }) as unknown as typeof fetch;
}

beforeEach(() => {
  jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
});

it('no teste, assina mensal e abre a página de pagamento do Asaas', async () => {
  servidor(emTeste, assinada);
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByText('Acaba em 06/01/2027')).toBeTruthy();
  expect(screen.getByText('Notas sem limite, com 1 caminhão')).toBeTruthy();
  expect(screen.getByText('R$ 11,11 por mês')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Assinar' }));

  expect(await screen.findByText('Próxima cobrança')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Cancelar o plano' }));
  expect(screen.getByText('Cancelando até 30/12/2026, pedimos a devolução de tudo o que foi pago.')).toBeTruthy();
  expect(chamadas[1]).toEqual({ url: '/api/method/rota.nucleo.plano.assinar', corpo: { ciclo: 'Mensal' } });
  expect(Linking.openURL).toHaveBeenCalledWith('https://www.asaas.com/i/ficticio');
});

it('dois toques em Assinar fazem um pedido só', async () => {
  let responder = (_: unknown) => {};
  servidor(emTeste, new Promise((ok) => { responder = ok; }));
  await renderRouter('./src/app', { initialUrl: '/plano' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Assinar' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Assinar' }));
  expect(chamadas.filter((c) => c.url.endsWith('plano.assinar'))).toHaveLength(1);
  responder(assinada);
  expect(await screen.findByText('Próxima cobrança')).toBeTruthy();
});

it('com atraso, mostra o bloqueio e o botão de pagar', async () => {
  const bloqueio = 'O pagamento do plano está atrasado desde 15/12/2026. Pague para voltar a emitir.';
  servidor({ ...assinada, bloqueio, devolucao_ate: null });
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByText(bloqueio)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Pagar agora' }));
  expect(Linking.openURL).toHaveBeenCalledWith('https://www.asaas.com/i/ficticio');
});

it('o Operador vê o plano, mas só o Gestor assina', async () => {
  servidor({ ...emTeste, gestor: false, fixo: true, veiculos: 0, mensal: 33.33, anual: 399.96 });
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByText('Só o Gestor da Empresa assina o plano.')).toBeTruthy();
  expect(screen.getByText(/valor fixo para a Empresa sem caminhão/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /^Assinar/ })).toBeNull();
});

it('o autônomo não vê preço nem cobrança', async () => {
  servidor({ mostrar: false });
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByText('Esta conta não tem plano.')).toBeTruthy();
  expect(screen.queryByText(/R\$/)).toBeNull();
});

it('assinada sem cobrança gerada ainda, avisa que ela chega antes do vencimento', async () => {
  servidor({ ...assinada, link: null, cobrancas: [] });
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByText('A cobrança aparece aqui quando o Asaas gerar, antes do vencimento.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Pagar agora' })).toBeNull();
  expect(screen.queryByText('Cobranças')).toBeNull();
});

it('cancelado com boleto, mostra o link onde o pagador pede a devolução', async () => {
  const devolucao = 'https://sandbox.asaas.com/solicitar-estorno/ficticio1';
  servidor({
    ...assinada, situacao: 'Cancelada', link: null, devolucao_ate: null,
    cobrancas: [{ ...assinada.cobrancas[0], situacao: 'Devolução pedida', devolucao_link: devolucao }],
  });
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByText('Plano cancelado')).toBeTruthy();
  expect(screen.getByText(/a devolução só começa depois que você informar os dados bancários/)).toBeTruthy();
  expect(screen.queryByText(/devolvemos/)).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Informar dados para a devolução' }));
  expect(Linking.openURL).toHaveBeenCalledWith(devolucao);
});

it('na reassinatura, avisa antes e depois de assinar que não há devolução automática', async () => {
  const cancelado = { ...emTeste, situacao: 'Cancelada', teste_ate: '2026-12-01', reassinatura: true };
  const bloqueio = 'O plano foi assinado de novo e volta a emitir quando a primeira cobrança for paga. Pague.';
  servidor(cancelado, { ...assinada, devolucao_ate: null, reassinatura: true, bloqueio });
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByText(/Assinando de novo, a emissão volta quando a primeira cobrança for paga/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Assinar de novo' }));

  expect(await screen.findByText(bloqueio)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Cancelar o plano' }));
  expect(screen.getByText('Cancelando, você usa até o fim do período pago, sem devolução automática.')).toBeTruthy();
  expect(screen.queryByText(/pedimos a devolução/)).toBeNull();
});

it('mostra a forma da cobrança e a reabre na página do Asaas; cancelado, diz até quando emite', async () => {
  const paga = { vencimento: '2026-12-07', valor: 11.11, situacao: 'Paga', link: null, devolucao_link: null, forma: 'Pix' };
  servidor({ ...assinada, cobrancas: [...assinada.cobrancas, paga] }, assinada);
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByText('Pix')).toBeTruthy();
  expect(screen.getByText('R$ 11,11, Pix')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Mudar a forma de pagar' }));
  expect(chamadas[1]).toEqual({ url: '/api/method/rota.nucleo.plano.mudar_forma', corpo: {} });
  expect(Linking.openURL).toHaveBeenCalledWith('https://www.asaas.com/i/ficticio');

  servidor({ ...assinada, situacao: 'Cancelada', emite_ate: '2027-02-21', link: null, cobrancas: [paga] });
  await renderRouter('./src/app', { initialUrl: '/plano' });
  expect(await screen.findByText('21/02/2027')).toBeTruthy();
});
