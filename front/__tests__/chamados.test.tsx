import { renderRouter, screen, fireEvent, waitFor } from 'expo-router/testing-library';

// O servidor é a fronteira: respostas no formato das de rota/nucleo/test_chamado.py.
type Resposta = { status: number; corpo: unknown };
let chamadas: { url: string; corpo: Record<string, string> }[] = [];

function servidor(...respostas: Resposta[]) {
  chamadas = [];
  globalThis.fetch = jest.fn(async (url: string, init: RequestInit) => {
    chamadas.push({ url, corpo: init.body ? JSON.parse(String(init.body)) : {} });
    const { status, corpo } = respostas.shift()!;
    return { ok: status < 300, status, json: async () => corpo } as Response;
  }) as typeof fetch;
}

const pedidoLgpd = {
  name: 'c1',
  ticket: null as string | null,
  assunto: 'LGPD, titular de dados: responder até 07/01/2027. Quais dados meus vocês guardam?',
  tipo: 'Titular de dados',
  prazo: '2027-01-07' as string | null,
  enviado_em: '2026-12-23 14:40:00',
};
const EMAIL = 'ze@exemplo.test';
const meus = (...chamados: unknown[]) => ({ status: 200, corpo: { message: { email: EMAIL, chamados } } });
const caiu = { status: 417, corpo: { exc_type: 'ValidationError', _server_messages: JSON.stringify([JSON.stringify({ message: 'Não conseguimos receber o chamado agora.' })]) } };

it('envia o pedido do titular de dados e diz que a resposta chega no e-mail, com o prazo', async () => {
  servidor(meus(), { status: 200, corpo: { message: { prazo: '2027-01-07', email: EMAIL } } }, meus(pedidoLgpd));
  await renderRouter('./src/app', { initialUrl: '/chamados' });

  expect(await screen.findByText(`A resposta chega no seu e-mail: ${EMAIL}`)).toBeTruthy();
  expect(screen.getByText('O seu nome, o seu e-mail e este texto vão para o nosso sistema de atendimento.')).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('O que aconteceu?'), 'Quais dados meus vocês guardam?');
  await fireEvent.press(screen.getByRole('checkbox', { name: /pedido sobre os meus dados/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Abrir chamado' }));

  expect(await screen.findByText(`Pedido recebido, não precisa repetir. A confirmação e a resposta chegam no e-mail ${EMAIL}. Prazo: até 07/01/2027.`)).toBeTruthy();
  expect(await screen.findByText('Enviado em 23/12/2026, 14h40. Resposta até 07/01/2027')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /LGPD, titular de dados/ })).toBeNull(); // sem número, não há o que abrir
  expect(chamadas[1]).toEqual({
    url: '/api/method/rota.nucleo.chamado.abrir',
    corpo: { texto: 'Quais dados meus vocês guardam?', tipo: 'Titular de dados', pedido: expect.any(String) },
  });
});

it('se o envio falha, o texto fica, e tentar de novo leva o mesmo pedido', async () => {
  servidor(meus(), caiu, caiu, caiu);
  await renderRouter('./src/app', { initialUrl: '/chamados' });
  await screen.findByText(`A resposta chega no seu e-mail: ${EMAIL}`);
  const campo = screen.getByLabelText('O que aconteceu?');
  await fireEvent.changeText(campo, 'Nota travada');
  for (const vez of [2, 3]) {
    await fireEvent.press(screen.getByRole('button', { name: 'Abrir chamado' }));
    await waitFor(() => expect(chamadas).toHaveLength(vez));
    expect(await screen.findByRole('alert')).toHaveTextContent('Não conseguimos receber o chamado agora.');
  }
  expect(campo.props.value).toBe('Nota travada');
  expect(chamadas[2].corpo.pedido).toBe(chamadas[1].corpo.pedido);
  await fireEvent.changeText(campo, 'Outra coisa');
  await fireEvent.press(screen.getByRole('button', { name: 'Abrir chamado' }));
  await waitFor(() => expect(chamadas).toHaveLength(4));
  expect(chamadas[3].corpo.pedido).not.toBe(chamadas[1].corpo.pedido); // outro texto é outro chamado
});

it('sem e-mail na conta, pede o e-mail antes de enviar', async () => {
  servidor({ status: 200, corpo: { message: { email: null, chamados: [] } } });
  await renderRouter('./src/app', { initialUrl: '/chamados' });
  expect(await screen.findByText('Falta o seu e-mail')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Abrir chamado' })).toBeDisabled();
});

it('o chamado antigo, com número, ainda abre com a resposta da equipe', async () => {
  servidor(meus({ ...pedidoLgpd, ticket: '0042' }), { status: 200, corpo: { message: { ticket: '0042', situacao: 'Respondido', respostas: ['Guardamos só o necessário.'] } } });
  await renderRouter('./src/app', { initialUrl: '/chamados' });

  await fireEvent.press(await screen.findByRole('button', { name: /LGPD, titular de dados/ }));

  expect(await screen.findByText('Equipe: Guardamos só o necessário.')).toBeTruthy();
  expect(chamadas[1].corpo).toEqual({ ticket: '0042' });
});

it('XML recusado pelo servidor aparece como aviso', async () => {
  const recusa = 'Não cole XML nem arquivo de certificado no chamado. Diga só o número da Nota.';
  servidor(
    meus(),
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
