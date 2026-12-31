import { renderRouter, screen, fireEvent } from 'expo-router/testing-library';

// O servidor é a fronteira: respostas no formato das de rota/nucleo/test_chamado.py.
type Resposta = { status: number; corpo: unknown };
let chamadas: { url: string; corpo: Record<string, string> }[] = [];

function servidor(...respostas: Resposta[]) {
  chamadas = [];
  globalThis.fetch = jest.fn(async (url: string, init: RequestInit) => {
    chamadas.push({ url, corpo: JSON.parse(String(init.body)) });
    const { status, corpo } = respostas.shift()!;
    return { ok: status < 300, status, json: async () => corpo } as Response;
  }) as typeof fetch;
}

const pedidoLgpd = {
  ticket: '0042',
  assunto: 'LGPD, titular de dados: responder até 07/01/2027. Quais dados meus vocês guardam?',
  tipo: 'Titular de dados',
  prazo: '2027-01-07',
  situacao: 'Aberto',
};

it('abre um pedido do titular de dados e vê o prazo de 15 dias', async () => {
  servidor(
    { status: 200, corpo: { message: [] } },
    { status: 200, corpo: { message: { ticket: '0042', prazo: '2027-01-07' } } },
    { status: 200, corpo: { message: [pedidoLgpd] } },
  );
  await renderRouter('./src/app', { initialUrl: '/chamados' });

  await fireEvent.changeText(screen.getByLabelText('O que aconteceu?'), 'Quais dados meus vocês guardam?');
  await fireEvent.press(screen.getByRole('checkbox', { name: /pedido sobre os meus dados/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Abrir chamado' }));

  expect(await screen.findByText('Pedido 0042 aberto. A resposta sai até 07/01/2027.')).toBeTruthy();
  expect(await screen.findByText(/Aberto: LGPD, titular de dados/)).toBeTruthy();
  expect(chamadas[1]).toEqual({
    url: '/api/method/rota.nucleo.chamado.abrir',
    corpo: { texto: 'Quais dados meus vocês guardam?', tipo: 'Titular de dados' },
  });
});

it('acompanha a resposta da equipe', async () => {
  servidor(
    { status: 200, corpo: { message: [{ ...pedidoLgpd, situacao: 'Respondido' }] } },
    {
      status: 200,
      corpo: { message: { ...pedidoLgpd, situacao: 'Respondido', respostas: ['Guardamos só o necessário.'] } },
    },
  );
  await renderRouter('./src/app', { initialUrl: '/chamados' });

  await fireEvent.press(await screen.findByText(/Respondido: LGPD/));

  expect(await screen.findByText('Equipe: Guardamos só o necessário.')).toBeTruthy();
  expect(chamadas[1].corpo).toEqual({ ticket: '0042' });
});

it('XML recusado pelo servidor aparece como aviso', async () => {
  const recusa = 'Não cole XML nem arquivo de certificado no chamado. Diga só o número da Nota.';
  servidor(
    { status: 200, corpo: { message: [] } },
    {
      status: 417,
      corpo: { exc_type: 'ValidationError', _server_messages: JSON.stringify([JSON.stringify({ message: recusa })]) },
    },
  );
  await renderRouter('./src/app', { initialUrl: '/chamados' });

  await fireEvent.changeText(screen.getByLabelText('O que aconteceu?'), '<cteProc/>');
  await fireEvent.press(screen.getByRole('button', { name: 'Abrir chamado' }));

  expect(await screen.findByRole('alert')).toHaveTextContent(recusa);
});
