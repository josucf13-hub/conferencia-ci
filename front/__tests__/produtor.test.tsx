import { ACEITE_DO_A1 } from '../src/termos';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

jest.mock('expo-document-picker', () => ({
  getDocumentAsync: async () => ({ canceled: false, assets: [{ name: 'maria.pfx', uri: 'blob:x', base64: 'data:application/x-pkcs12;base64,MIIKecpf' }] }),
}));

// Formato de rota.nucleo.empresa.minha e rota.nucleo.certificado.meu_certificado (rota/frete/test_produtor_rural.py).
const semEmpresa = { empresa: null, convites: [], produtor_rural: true };
const produtor = {
  empresa: { name: 'p1', cnpj: null, cpf: '23108587811', razao_social: 'MARIA DO MILHO FICTICIA', rntrc: null },
  eu: { papel: 'Gestor', pode_emitir: 0 },
  convites: [],
  aviso: null as string | null,
};
const meu = {
  emitente: { cnpj: null, razao_social: 'MARIA DO MILHO FICTICIA', inscricao_estadual: '101234567', logradouro: 'Fazenda Fictícia', cep: '74000000' },
  certificado: { situacao: 'Ativo', tipo: 'A1', validade: '2027-12-25', dias_para_vencer: 365, renovar: false },
};

const chamadas: { url: string; corpo?: unknown }[] = [];
function servidor(respostas: Record<string, unknown>) {
  chamadas.length = 0;
  const padrao: Record<string, unknown> = { listar_entidades: [], meu_certificado: meu, enviar: meu, salvar_emitente: meu };
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    chamadas.push({ url, corpo: init?.body ? JSON.parse(init.body) : undefined });
    const metodo = url.split('.').pop() as string;
    const resposta = metodo in respostas ? respostas[metodo] : padrao[metodo];
    return { json: async () => ({ message: (await resposta) ?? {} }) };
  }) as unknown as typeof fetch;
}
const corpo = (fim: string) => chamadas.find((c) => c.url.endsWith(fim))?.corpo;

it('entra com o e-CPF, sem CNPJ, sem PIN e sem cadastrar Empresa', async () => {
  servidor({ minha: semEmpresa });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  await fireEvent.press(await screen.findByRole('radio', { name: 'Produtor rural com CPF' }));
  expect(screen.queryByLabelText('Crie um PIN de 6 números')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Escolher o e-CPF (.pfx)' }));
  await fireEvent.changeText(screen.getByLabelText('Senha do e-CPF'), 'senha-ficticia');
  await fireEvent.press(screen.getByRole('button', { name: 'Entrar como produtor rural' }));
  // Sem o termo do certificado, nada sai do aparelho.
  await screen.findByText(ACEITE_DO_A1);
  expect(corpo('certificado.enviar')).toBeUndefined();
  await fireEvent.press(screen.getByRole('checkbox', { name: /^Li o Termo de guarda e uso do certificado A1/ }));
  await fireEvent.press(screen.getByRole('button', { name: 'Entrar como produtor rural' }));
  await waitFor(() => expect(corpo('certificado.enviar')).toEqual({ pfx_secret: 'MIIKecpf', password: 'senha-ficticia', aceite_do_termo: 1 }));
  expect(corpo('empresa.criar')).toBeUndefined();
});

it('com a chave desligada a tela não oferece o CPF', async () => {
  servidor({ minha: { ...semEmpresa, produtor_rural: false } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  expect(await screen.findByRole('link', { name: 'Enviar o certificado' })).toBeTruthy();
  expect(screen.queryByRole('radio', { name: 'Produtor rural com CPF' })).toBeNull();
});

it('o produtor vê o próprio CPF, salva o endereço e não vê CNPJ, equipe nem frota', async () => {
  servidor({ minha: { ...produtor, aviso: 'O cadastro de produtor rural com CPF está desligado.' } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  expect(await screen.findByText(/231\.085\.878-11/)).toBeTruthy();
  expect(screen.getByText('O cadastro de produtor rural com CPF está desligado.')).toBeTruthy();
  expect(screen.queryByText(/CNPJ|Equipe|Veículos/)).toBeNull();
  await waitFor(() => expect(screen.getByLabelText('Rua').props.value).toBe('Fazenda Fictícia'));
  await fireEvent.changeText(screen.getByLabelText('CEP'), '74000001');
  await fireEvent.press(screen.getByRole('button', { name: 'Salvar endereço' }));
  await waitFor(() => expect(corpo('salvar_emitente')).toMatchObject({ cep: '74000001', logradouro: 'Fazenda Fictícia', inscricao_estadual: '101234567' }));
});

it('o que o produtor digita antes de o cadastro chegar não se perde', async () => {
  let chegar = (_: unknown) => {};
  let vez = 0;
  // A tela Empresa pergunta antes; a segunda vez é a do cadastro do produtor, que demora.
  servidor({ minha: produtor, get meu_certificado() { return vez++ ? new Promise((pronto) => (chegar = pronto)) : meu; } });
  await renderRouter('./src/app', { initialUrl: '/empresa' });
  await fireEvent.changeText(await screen.findByLabelText('Rua'), 'Sítio Novo');
  await act(async () => chegar(meu));
  await waitFor(() => expect(screen.getByLabelText('CEP').props.value).toMatch(/^74000-?000$/));
  expect(screen.getByLabelText('Rua').props.value).toBe('Sítio Novo');
});
