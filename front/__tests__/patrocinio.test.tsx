import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

// Formatos de rota/frete/patrocinio.py e de rota.nucleo.plano.meu_plano (rota/frete/test_patrocinio.py).
const chamadas: { url: string; corpo?: unknown }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const dada = respostas[url.split('?')[0].split('.').pop() as string];
    const resposta = typeof dada === 'function' ? await dada() : dada;
    return { json: async () => (resposta?.falha ? { _server_messages: JSON.stringify([JSON.stringify({ message: resposta.falha })]) } : { message: resposta }) };
  }) as unknown as typeof fetch;
}
const corpo = (metodo: string) => chamadas.find((c) => c.url.endsWith(metodo))?.corpo;

const painel = {
  entidade: null, ligada: true, preco: 300, preco_anual: 3240, membros: null, pessoas: [], ciclo: null, assinada: false, valor: null, renovacao: null,
  venceu_em: null, cobrancas: [],
};
const plano = {
  mostrar: true, ligada: true, gestor: true, situacao: 'Em teste', teste_ate: '2027-01-31', mensal: 300, anual: 3600, veiculos: 1, fixo: false,
  bloqueio: null, link: null, cobrancas: [], convites: [], patrocinio: null,
};
const patrocinio = { quem: 'Sindicato A', ativa: true, pago: true, inicio: '2027-02-01', fim: null, assumir_ate: null, venceu_em: null };

it('a Empresa convida por CNPJ, escolhe pagar por ano e vê a cobrança', async () => {
  servidor({
    painel,
    convidar: {
      ...painel, assinada: true, ciclo: 'Anual', valor: 3240, renovacao: '2027-02-16',
      pessoas: [{ name: 'p1', nome: 'ZE DA ESTRADA', situacao: 'Ativa', pago: false, inicio: '2027-02-16', fim: null }],
      cobrancas: [{ vencimento: '2027-02-16', valor: 3240, situacao: 'Pendente', link: 'https://exemplo.com', devolucao_link: null }],
    },
  });
  await renderRouter('./src/app', { initialUrl: '/frete/patrocinio' });

  await fireEvent.changeText(await screen.findByLabelText('CNPJ do Caminhoneiro'), '11.222.333/0001-81');
  await fireEvent.press(screen.getByText('Por ano'));
  await fireEvent.press(screen.getByRole('button', { name: 'Convidar' }));

  expect(await screen.findByText('Aceitou. A cobertura a partir de 16/02/2027 espera o seu pagamento')).toBeTruthy();
  expect(screen.getByText(/16\/02\/2027: R\$\s3\.240,00, pendente/)).toBeTruthy();
  expect(screen.getByRole('button', { name: /Pagar R\$\s3\.240,00/ })).toBeTruthy();
  expect(screen.queryByText('Como pagar')).toBeNull(); // com a assinatura feita, o ciclo não muda
  expect(corpo('convidar')).toEqual({ cnpj: '11222333000181', ciclo: 'Anual' });
});

it('a Entidade escolhe o membro e para de pagar', async () => {
  const pessoa = { name: 'p1', nome: 'ZE DA ESTRADA', situacao: 'Ativa', pago: true, inicio: '2027-02-16', fim: '2027-02-28' };
  servidor({
    painel: { ...painel, entidade: 'Sindicato A', membros: [{ name: 'm1', nome: 'ANA DO CAMINHAO' }], pessoas: [pessoa] },
    parar: { ...painel, pessoas: [{ ...pessoa, situacao: 'Encerrada' }] },
  });
  await renderRouter('./src/app', { initialUrl: '/frete/patrocinio?entidade=Sindicato%20A' });

  expect(await screen.findByText('Pago até 28/02/2027')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Parar de pagar o plano de ZE DA ESTRADA' }));
  expect(corpo('parar')).toBeUndefined(); // o primeiro toque só pergunta
  expect(screen.getByText('Parar de pagar o plano de ZE DA ESTRADA? A pessoa recebe um aviso e continua coberta até 28/02/2027, porque já está pago.')).toBeTruthy();
  expect(screen.getByText(/É a última pessoa que você paga: a sua assinatura acaba/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Continuar pagando' }));
  expect(screen.queryByRole('button', { name: 'Sim, parar de pagar' })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Parar de pagar o plano de ZE DA ESTRADA' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Sim, parar de pagar' }));
  expect(await screen.findByText('Saiu. Coberto até 28/02/2027')).toBeTruthy();
  expect(corpo('parar')).toEqual({ entidade: 'Sindicato A', patrocinado: 'p1' });
});

it('o TAC aceita, espera o pagamento e, pago, deixa de ver o preço', async () => {
  servidor({ meu_plano: { ...plano, convites: [{ name: 'c1', quem: 'Sindicato A' }] }, aceitar_patrocinio: { ...plano, patrocinio: { ...patrocinio, pago: false } } });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/plano' });
  expect(await screen.findByRole('button', { name: 'Recusar Sindicato A' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Aceitar que Sindicato A pague' }));
  expect(await screen.findByText(/A cobertura só começa quando o pagamento for feito/)).toBeTruthy();
  expect(corpo('aceitar_patrocinio')).toEqual({ convite: 'c1' });
  expect(screen.getByRole('button', { name: 'Assinar' })).toBeTruthy(); // sem cobertura, ele ainda pode assinar o dele
  await unmount();

  servidor({ meu_plano: { ...plano, patrocinio } });
  await renderRouter('./src/app', { initialUrl: '/plano' });
  expect(await screen.findByText(/Sindicato A paga o seu plano a partir de 01\/02\/2027/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Assinar' })).toBeNull();
});

it('com quem paga em atraso, mostra até quando vale e até quando assumir', async () => {
  servidor({ meu_plano: { ...plano, patrocinio: { ...patrocinio, venceu_em: '2027-03-01', fim: '2027-03-08', assumir_ate: '2027-03-15' } } });
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/plano' });
  expect(await screen.findByText(/vale até 08\/03\/2027.*assine o seu próprio plano até 15\/03\/2027/)).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Assinar' })).toBeTruthy();
  await unmount();

  // Sem um mês inteiro pago não há os 7 dias a mais.
  servidor({ meu_plano: { ...plano, patrocinio: { ...patrocinio, ativa: false, fim: '2027-02-28' } } });
  await renderRouter('./src/app', { initialUrl: '/plano' });
  expect(await screen.findByText(/assine o seu próprio plano até 28\/02\/2027/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Sair do patrocínio' })).toBeNull();
});

it('antes de convidar, diz quanto custa, para quantos e até quando', async () => {
  servidor({ painel });
  await renderRouter('./src/app', { initialUrl: '/frete/patrocinio' });

  expect(await screen.findByText(/^R\$\s300,00 por mês$/)).toBeTruthy();
  expect(screen.getByText('1 Caminhoneiro, com os caminhões dele')).toBeTruthy();
  expect(screen.getByText('1 mês por pagamento. Renova até você parar')).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'Por ano' }));
  expect(screen.getByText(/^R\$\s3\.240,00 por ano$/)).toBeTruthy();
  expect(screen.getByText('1 ano por pagamento. Renova até você parar')).toBeTruthy();
  const tela = JSON.stringify(screen.toJSON());
  expect(tela.indexOf('Para quantos')).toBeLessThan(tela.lastIndexOf('"Convidar"'));
});

it('com cobrança a pagar, o valor e quantos vêm em cima, e a que vence antes é a primeira', async () => {
  const pessoa = { name: 'p1', nome: 'ZE DA ESTRADA', situacao: 'Ativa', pago: true, inicio: '2027-01-16', fim: '2027-02-15' };
  servidor({
    painel: {
      ...painel, assinada: true, ciclo: 'Mensal', valor: 600, renovacao: '2027-02-16', pessoas: [pessoa, { ...pessoa, name: 'p2', nome: 'ANA', situacao: 'Convidada', pago: false }],
      cobrancas: [ // o servidor manda da mais nova para a mais velha
        { vencimento: '2027-02-16', valor: 600, situacao: 'Pendente', link: 'https://exemplo.com/2', devolucao_link: null },
        { vencimento: '2027-02-01', valor: 150, situacao: 'Pendente', link: 'https://exemplo.com/1', devolucao_link: null },
        { vencimento: '2027-01-16', valor: 300, situacao: 'Paga', link: null, devolucao_link: null },
      ],
    },
  });
  await renderRouter('./src/app', { initialUrl: '/frete/patrocinio' });

  expect(await screen.findByText(/^R\$\s600,00$/)).toBeTruthy();
  expect(screen.getByText('Caminhoneiros que aceitaram')).toBeTruthy();
  expect(screen.getByText('1')).toBeTruthy();
  expect(screen.getByText('Os dias até 16/02/2027 e, depois, cada renovação')).toBeTruthy();
  expect(screen.getAllByRole('button', { name: /^Pagar R/ }).map((b) => b.props['aria-label'] ?? b.props.accessibilityLabel)).toEqual([
    expect.stringMatching(/^Pagar R\$\s150,00, vencimento 01\/02\/2027$/), expect.stringMatching(/^Pagar R\$\s600,00, vencimento 16\/02\/2027$/),
  ]);
  expect(screen.queryByText(/16\/01\/2027: R/)).toBeNull(); // a paga fica recolhida
  await fireEvent.press(screen.getByRole('button', { name: 'Outras cobranças (1)' }));
  expect(screen.getByText(/16\/01\/2027: R\$\s300,00, paga/)).toBeTruthy();
});

it('ao voltar para a tela, lê de novo sem apagar o CNPJ digitado', async () => {
  const respostas: Record<string, unknown> = { painel };
  servidor(respostas);
  await renderRouter('./src/app', { initialUrl: '/frete/patrocinio' });
  await fireEvent.changeText(await screen.findByLabelText('CNPJ do Caminhoneiro'), '11.222');
  await act(async () => router.push('/frete/avisos'));
  respostas.painel = { ...painel, pessoas: [{ name: 'p1', nome: 'ZE DA ESTRADA', situacao: 'Recusada', pago: false, inicio: null, fim: null }] };
  await act(async () => router.back());
  expect(await screen.findByText('Recusou o convite')).toBeTruthy();
  expect(screen.getByLabelText('CNPJ do Caminhoneiro').props.value).toBe('11.222');
});

it('a leitura que o servidor atrasou não desfaz o convite que acabou de sair', async () => {
  const convidada = { name: 'p1', nome: 'CNPJ 11222333000181', situacao: 'Convidada', pago: false, inicio: null, fim: null };
  const respostas: Record<string, unknown> = { painel, convidar: { ...painel, pessoas: [convidada] } };
  servidor(respostas);
  await renderRouter('./src/app', { initialUrl: '/frete/patrocinio' });
  await screen.findByLabelText('CNPJ do Caminhoneiro');
  await act(async () => router.push('/frete/avisos'));
  let chega = (_: unknown) => {};
  respostas.painel = () => new Promise((pronto) => (chega = pronto));
  await act(async () => router.back());
  await fireEvent.changeText(screen.getByLabelText('CNPJ do Caminhoneiro'), '11222333000181');
  await fireEvent.press(screen.getByRole('button', { name: 'Convidar' }));
  expect(await screen.findByText('Convite sem resposta')).toBeTruthy();
  await act(async () => chega(painel));
  expect(screen.getByText('Convite sem resposta')).toBeTruthy();
});

it('sem resposta, oferece tentar de novo; com o Frete desligado, só o aviso', async () => {
  const respostas: Record<string, unknown> = { painel: { falha: 'O servidor não respondeu.' } };
  servidor(respostas);
  const { unmount } = await renderRouter('./src/app', { initialUrl: '/frete/patrocinio' });
  expect(await screen.findByText('O servidor não respondeu.')).toBeTruthy();
  respostas.painel = painel;
  await fireEvent.press(screen.getByRole('button', { name: 'Tentar de novo' }));
  expect(await screen.findByRole('button', { name: 'Convidar' })).toBeTruthy();
  await unmount();

  servidor({ painel: { falha: 'O Frete ainda não está aberto.' } });
  await renderRouter('./src/app', { initialUrl: '/frete/patrocinio?entidade=Entidade%20A' });
  expect(await screen.findByText('O Frete ainda não está aberto.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Tentar de novo' })).toBeNull();
  expect(screen.queryByText('Voltar à Entidade')).toBeNull();
});

it('parar de pagar quem ainda não está pago diz que a cobertura não começa, e com mais gente a assinatura continua', async () => {
  const pessoa = { name: 'p1', nome: 'ZE DA ESTRADA', situacao: 'Ativa', pago: false, inicio: '2027-02-16', fim: null };
  servidor({ painel: { ...painel, pessoas: [pessoa, { ...pessoa, name: 'p2', nome: 'ANA', pago: true, fim: '2027-02-28' }] } });
  await renderRouter('./src/app', { initialUrl: '/frete/patrocinio' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Parar de pagar o plano de ZE DA ESTRADA' }));
  expect(screen.getByText('Parar de pagar o plano de ZE DA ESTRADA? A pessoa recebe um aviso, e a cobertura que esperava o seu pagamento não começa.')).toBeTruthy();
  expect(screen.queryByText(/É a última pessoa/)).toBeNull();
});
