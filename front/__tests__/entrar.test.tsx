import { renderRouter, screen, fireEvent, waitFor } from 'expo-router/testing-library';
import { Linking } from 'react-native';

jest.mock('expo-document-picker', () => ({
  // Como o seletor da web devolve: o arquivo lido como data URL.
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'empresa.pfx', uri: 'blob:x', base64: 'data:application/x-pkcs12;base64,MIIKpfx' }] }),
}));
jest.mock('../src/aparelho', () => ({ chavePublica: async () => 'CHAVE-PUBLICA-DESTE-APARELHO' }));

// O servidor é a fronteira: respostas copiadas das que o Frappe devolve (rota/nucleo/test_entrar.py).
type Resposta = { status: number; corpo: unknown };
const cpfInvalido: Resposta = {
  status: 417,
  corpo: {
    exc_type: 'ValidationError',
    _server_messages: JSON.stringify([JSON.stringify({ message: 'CPF inválido.', indicator: 'red' })]),
  },
};

let chamadas: { url: string; corpo: Record<string, string> }[] = [];

function servidor(...respostas: Resposta[]) {
  chamadas = [];
  globalThis.fetch = jest.fn(async (url: string, init: RequestInit) => {
    chamadas.push({ url, corpo: init.body ? JSON.parse(String(init.body)) : {} });
    const { status, corpo } = respostas.shift()!;
    return { ok: status < 300, status, json: async () => corpo } as Response;
  }) as typeof fetch;
}

it('quem abre o app cai na tela Entrar do Nota Fácil Caminhoneiro', async () => {
  await renderRouter('./src/app', { initialUrl: '/' });

  expect(screen).toHavePathname('/entrar');
  expect(screen.getByText('Nota Fácil Caminhoneiro').props.children).toBe('Nota Fácil\nCaminhoneiro'); // em duas linhas
  expect(screen.getByRole('heading', { name: 'Entrar' })).toBeTruthy();
});

it('criar conta: CPF e e-mail; o sexto número do código já entra e vai ao Início', async () => {
  servidor(
    { status: 200, corpo: { message: { enviado: true } } },
    { status: 200, corpo: { message: { situacao: 'Não verificada' } } },
    { status: 200, corpo: { message: { falta: { versao: '1.0', ja_aceitou: false, vale_desde: null } } } },
    { status: 200, corpo: { message: { falta: null } } },
  );
  await renderRouter('./src/app', { initialUrl: '/entrar' });

  await fireEvent.changeText(screen.getByLabelText('CPF'), '529.982.247-25');
  await fireEvent.press(screen.getByRole('button', { name: 'Criar conta' }));
  await fireEvent.changeText(await screen.findByLabelText('E-mail'), 'joao@');
  await fireEvent.press(screen.getByRole('button', { name: 'Receber código' }));
  expect(await screen.findByText('Marque que você leu e aceita os Termos de uso.')).toBeTruthy(); // a caixa nasce desmarcada
  expect(screen.getByText('Confira o e-mail. Exemplo: nome@email.com')).toBeTruthy(); // os dois erros de uma vez
  await fireEvent.changeText(screen.getByLabelText('E-mail'), 'joao@exemplo.com');
  expect(chamadas).toHaveLength(0);
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Li e aceito os Termos de uso' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Receber código' }));
  // A tela não sabe se o CPF já tem conta: o texto serve para os dois casos.
  expect(await screen.findByText(/^Primeiro acesso: o código foi para joao@exemplo\.com\. Se este CPF já tem conta/)).toBeTruthy();
  expect(screen.getByLabelText('Código').props.autoComplete).toBe('one-time-code');
  await fireEvent.changeText(screen.getByLabelText('Código'), '12345');
  expect(chamadas).toHaveLength(1);
  await fireEvent.changeText(screen.getByLabelText('Código'), '123456');

  await waitFor(() => expect(screen).toHavePathname('/inicio'));
  expect(chamadas.slice(0, 2).map((c) => c.url)).toEqual(['/api/method/rota.nucleo.entrar.pedir_codigo', '/api/method/rota.nucleo.entrar.entrar']);
  expect(chamadas[0].corpo).toEqual({ cpf: '52998224725', email: 'joao@exemplo.com' });
  expect(chamadas[1].corpo).toEqual({ cpf: '52998224725', codigo: '123456' });
  expect(chamadas[3]).toEqual({ url: '/api/method/rota.nucleo.doctype.texto_legal.texto_legal.aceitar', corpo: { versao: '1.0' } });
  expect(screen.queryByRole('button', { name: 'Aceitar e continuar' })).toBeNull(); // já aceitou no cadastro
});

it('com a sessão valendo, abrir o app vai ao Início sem pedir código e sem ter Nota', async () => {
  const g = globalThis as { rota?: unknown };
  g.rota = { csrf: 'token', desk: null };
  try {
    servidor();
    await renderRouter('./src/app', { initialUrl: '/' });
    await waitFor(() => expect(screen).toHavePathname('/inicio'));
    expect(chamadas.filter((c) => c.url.includes('nucleo.entrar'))).toHaveLength(0);
  } finally {
    delete g.rota;
  }
});

it('aberta pelo app instalado, depois do código só oferece voltar ao app (#99)', async () => {
  servidor(
    { status: 200, corpo: { message: { enviado: true, destino: 'j***@exemplo.com' } } },
    { status: 200, corpo: { message: { situacao: 'Verificada' } } },
  );
  const ir = jest.fn();
  Object.assign(globalThis, { location: { assign: ir } });
  const pedido = 'client_id=bom-trecho-app&redirect_uri=bomtrecho%3A%2F%2Fentrar&state=e1&code_challenge=abc';
  await renderRouter('./src/app', { initialUrl: `/entrar?app=${encodeURIComponent(pedido)}` });

  await fireEvent.changeText(screen.getByLabelText('CPF'), '529.982.247-25');
  await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
  await fireEvent.changeText(await screen.findByLabelText('Código'), '123456'); // o sexto número já entra
  await fireEvent.press(await screen.findByRole('button', { name: 'Voltar ao app' }));

  const [caminho, dados] = ir.mock.calls[0][0].split('?');
  expect(caminho).toBe('/api/method/frappe.integrations.oauth2.authorize');
  expect(Object.fromEntries(new URLSearchParams(dados))).toEqual(Object.fromEntries(new URLSearchParams(pedido)));
  expect(screen.queryByText('Criar nota')).toBeNull();
});

it('mostra o motivo quando o servidor recusa', async () => {
  servidor(cpfInvalido, {
    status: 429,
    corpo: { message: { erro: 'Muitos pedidos de código. Espere uma hora e tente de novo.' } },
  });
  await renderRouter('./src/app', { initialUrl: '/entrar' });

  await fireEvent.changeText(screen.getByLabelText('CPF'), '529.982.247-25');
  await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
  expect(await screen.findByText('CPF inválido.')).toBeTruthy();

  await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
  expect(await screen.findByText(/Espere uma hora/)).toBeTruthy();
});

it('quem não tem o certificado acha o suporte sem entrar', async () => {
  const abrir = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  servidor({ status: 200, corpo: { message: { enviado: true } } });
  await renderRouter('./src/app', { initialUrl: '/entrar' });
  await fireEvent.changeText(screen.getByLabelText('CPF'), '529.982.247-25');
  await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
  await fireEvent.press(await screen.findByText('Perdi esse e-mail ou ele não é meu'));
  await fireEvent.press(screen.getByRole('link', { name: 'Ver o e-mail e o telefone do suporte' }));
  expect(abrir).toHaveBeenCalledWith('/termos'); // sem o contato na página, o dos Termos
});

it('a entrada mostra o e-mail, depois o telefone do SAC com o horário, e quem é a empresa', async () => {
  const abrir = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  const antes = (globalThis as { rota?: object }).rota;
  Object.assign(globalThis, { rota: { ...antes, suporte: { email: 'ajuda@exemplo.test', telefone: '(61) 3333-4444', ligar: '+556133334444', empresa: 'FICTICIA LTDA, CNPJ 00.000.000/0000-00, Rua de Teste, 1' } } });
  try {
    await renderRouter('./src/app', { initialUrl: '/entrar' });
    expect(screen.getByText(/De segunda a sexta, das 10h às 18h, no horário de Brasília/)).toBeTruthy();
    expect(screen.getByText('FICTICIA LTDA, CNPJ 00.000.000/0000-00, Rua de Teste, 1')).toBeTruthy();
    expect(screen.queryByText(/Ligar para/)).toBeNull();
    await fireEvent.press(screen.getByRole('link', { name: /^Telefone \(SAC\)/ }));
    expect(abrir).toHaveBeenLastCalledWith('tel:+556133334444');
    await fireEvent.press(screen.getByRole('link', { name: /^Mandar um e-mail/ }));
    expect(abrir).toHaveBeenLastCalledWith('mailto:ajuda@exemplo.test');
  } finally {
    Object.assign(globalThis, { rota: antes });
  }
});

it('perdeu o e-mail ou ele não é da pessoa: o dono retoma a conta com o A1 e o código do e-mail novo', async () => {
  servidor(
    { status: 200, corpo: { message: { enviado: true } } },
    { status: 200, corpo: { message: [{ caminho: 'CNTA', aberto: false }] } }, // rota.nucleo.cadastro.caminhos
    // Formato de rota.nucleo.retomada.retomar (rota/nucleo/test_retomada.py).
    { status: 400, corpo: { message: { erro: 'Este certificado é de outro responsável pelo CNPJ e só vale na conta do CPF dele.' } } },
    { status: 200, corpo: { message: { enviado: true, destino: 'd***@exemplo.com' } } },
    { status: 200, corpo: { message: { situacao: 'Não verificada' } } },
  );
  await renderRouter('./src/app', { initialUrl: '/entrar' });

  await fireEvent.changeText(screen.getByLabelText('CPF'), '529.982.247-25');
  await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
  await fireEvent.press(await screen.findByText('Perdi esse e-mail ou ele não é meu'));
  await fireEvent.press(screen.getByRole('button', { name: 'Escolher arquivo .pfx' }));
  await fireEvent.changeText(screen.getByLabelText('Senha do certificado'), 'senha-do-a1');
  await fireEvent.changeText(screen.getByLabelText('Seu e-mail'), 'dono@exemplo.com');
  await fireEvent.press(await screen.findByRole('button', { name: 'Retomar a conta' }));
  expect(await screen.findByText(/outro responsável/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Retomar a conta' }));

  // A conta só passa ao dono com o código que chegou no e-mail novo.
  expect(await screen.findByText(/Enviamos um código para d\*\*\*@exemplo.com/)).toBeTruthy();
  expect(screen).toHavePathname('/entrar');
  await fireEvent.changeText(screen.getByLabelText('Código'), '654321');
  await fireEvent.press(screen.getByRole('button', { name: 'Confirmar o e-mail' }));

  await waitFor(() => expect(screen).toHavePathname('/inicio'));
  expect(chamadas[2].url).toBe('/api/method/rota.nucleo.retomada.retomar');
  expect(chamadas[2].corpo).toEqual({
    cpf: '52998224725',
    email: 'dono@exemplo.com',
    pfx_secret: 'MIIKpfx',
    password: 'senha-do-a1',
    chave_aparelho: 'CHAVE-PUBLICA-DESTE-APARELHO',
  });
  expect(chamadas[4].url).toBe('/api/method/rota.nucleo.retomada.confirmar');
  expect(chamadas[4].corpo).toEqual({ cpf: '52998224725', codigo: '654321', chave_aparelho: 'CHAVE-PUBLICA-DESTE-APARELHO' });
});

it('CPF incompleto ou com número trocado: diz o que falta junto do campo e não chama o servidor', async () => {
  servidor();
  await renderRouter('./src/app', { initialUrl: '/entrar' });
  const cpf = await screen.findByLabelText('CPF');
  await fireEvent.changeText(cpf, '529982247');
  expect(screen.getByLabelText('CPF').props.value).toBe('529.982.247');
  await fireEvent.press(screen.getByRole('button', { name: 'Já tenho conta' }));
  expect(screen.getByRole('alert')).toHaveTextContent('Faltam 2 números no CPF.');

  await fireEvent.changeText(cpf, '529.982.247-26');
  expect(screen.queryByRole('alert')).toBeNull(); // corrigindo, o aviso sai
  await fireEvent.press(screen.getByRole('button', { name: 'Criar conta' }));
  expect(screen.getByRole('alert')).toHaveTextContent('Confira o CPF: um dos números não bate.');
  expect(screen.queryByLabelText('E-mail')).toBeNull();
  expect(chamadas).toHaveLength(0);
});

it('quem cria a conta segue em Criar conta no código, e pedir outro manda outro sem redigitar', async () => {
  const enviado = { status: 200, corpo: { message: { enviado: true } } };
  servidor(enviado, enviado);
  await renderRouter('./src/app', { initialUrl: '/entrar' });
  await fireEvent.changeText(screen.getByLabelText('CPF'), '529.982.247-25');
  await fireEvent.press(screen.getByRole('button', { name: 'Criar conta' }));
  await fireEvent.changeText(await screen.findByLabelText('E-mail'), 'joao@exemplo.com');
  await fireEvent.press(screen.getByRole('checkbox', { name: 'Li e aceito os Termos de uso' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Receber código' }));

  await fireEvent.changeText(await screen.findByLabelText('Código'), '123');
  expect(screen.getByRole('heading', { name: 'Criar conta' })).toBeTruthy();
  await fireEvent.press(screen.getByText('Pedir outro código'));
  expect(await screen.findByText(/^Pedimos outro código\. O de antes não vale mais\./)).toBeTruthy();
  expect(chamadas.map((c) => c.corpo)).toEqual([0, 1].map(() => ({ cpf: '52998224725', email: 'joao@exemplo.com' })));
  expect(screen.getByLabelText('Código').props.value).toBe('');
  await fireEvent.press(screen.getByText('Corrigir o CPF ou o e-mail'));
  expect(screen.getByLabelText('E-mail').props.value).toBe('joao@exemplo.com');
});
