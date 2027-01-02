import { render } from '@testing-library/react-native';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { Retomar } from '../src/retomar';

// O app é só o Nota Fácil Caminhoneiro: com o caminho da CNTA fechado, nenhuma tela cita a CNTA nem outro nome (GLOSSARY, Marca).
const PROIBIDO = /CNTA|\bPAA\b|\bPES\b|Rota ?F[aá]cil|Fechou Nota|v[ií]nculo|Nota Fácil(?!\s+Caminhoneiro)/i;
const DO_APARELHO = { chave_publica: null, pin: false };

const cadastro = (caminho: string) => ({
  caminhoneiro: { name: 'C1', nome: 'JOAO FICTICIO', caminho, celular: '61988887777' }, veiculos: [], apolice: null,
  cnta_ativa: false, nfse_do_cpf: null, aviso_email: 'pessoa@example.com',
});
const pessoas = {
  'só com CPF': {
    meu_cadastro: cadastro('CNTA'), 'certificado.meu': { emitente: null, certificado: null },
    posso_emitir: { pode: false, falta: ['caminhao'], caminho: 'CNTA', cnta_ativa: false, so_cpf: true, emitente: null, certificado: null, liberacao: null, aparelho: DO_APARELHO },
  },
  'com CNPJ': {
    meu_cadastro: cadastro('Certificado próprio'), 'certificado.meu': { emitente: null, certificado: null },
    posso_emitir: { pode: false, falta: ['certificado'], caminho: 'Certificado próprio', cnta_ativa: false, emitente: null, certificado: null, liberacao: null, aparelho: DO_APARELHO },
  },
};
const iguais = {
  'cadastro.caminhos': [
    { caminho: 'Certificado próprio', titulo: 'Tenho CNPJ', explicacao: 'Você emite com o seu CNPJ.', aberto: true },
    { caminho: 'CNTA', titulo: 'Só tenho CPF', explicacao: 'Você emite na Nota Fiscal Fácil, o aplicativo do governo.', aberto: false },
  ],
  'nucleo.parceiro.': { aguardando: null, parceiros: [] }, 'chamado': { email: 'pessoa@example.com', chamados: [] },
  'empresa.minha': { empresa: null }, meu_plano: { mostrar: false }, 'notas.listar': { notas: [] },
};

function servidor(respostas: Record<string, unknown>) {
  globalThis.fetch = jest.fn(async (url: string) => {
    const chave = Object.keys(respostas).find((k) => String(url).includes(k));
    return { ok: true, json: async () => ({ message: chave ? respostas[chave] : [] }) };
  }) as unknown as typeof fetch;
}

/** Tudo o que se lê ou se ouve na tela: os textos e os rótulos. */
function lido(no: unknown, saida: string[] = []): string[] {
  if (typeof no === 'string') saida.push(no);
  else if (Array.isArray(no)) no.forEach((n) => lido(n, saida));
  else if (no && typeof no === 'object') {
    const { props, children } = no as { props?: Record<string, unknown>; children?: unknown };
    for (const p of ['aria-label', 'accessibilityLabel', 'placeholder', 'title', 'alt']) if (typeof props?.[p] === 'string') saida.push(props[p] as string);
    lido(children, saida);
  }
  return saida;
}

const TELAS = ['/inicio', '/documentos', '/documentos?ver=certificado', '/eu', '/nota', '/notas', '/chamados', '/plano', '/entrar'];
describe.each(Object.entries(pessoas))('%s', (_quem, respostas) => {
  it.each(TELAS)('%s só fala do Nota Fácil Caminhoneiro', async (initialUrl) => {
    servidor({ ...iguais, ...respostas });
    await renderRouter('./src/app', { initialUrl });
    await waitFor(() => expect(lido(screen.toJSON()).length).toBeGreaterThan(3));
    for (let i = 0; i < 10; i++) await act(async () => { jest.advanceTimersByTime(20); }); // as respostas do servidor chegam à tela
    expect(lido(screen.toJSON()).filter((t) => PROIBIDO.test(t))).toEqual([]);
  });
});

it('salvar o cadastro de quem só tem CPF não promete aviso', async () => {
  servidor({ ...iguais, ...pessoas['só com CPF'] });
  await renderRouter('./src/app', { initialUrl: '/documentos' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Salvar cadastro' }));
  expect(await screen.findByText('Cadastro salvo.')).toBeTruthy();
  expect(lido(screen.toJSON()).filter((t) => PROIBIDO.test(t))).toEqual([]);
});

it('retomar a conta pede só o certificado', async () => {
  servidor(iguais);
  await render(<Retomar cpf="52998224725" aoEntrar={async () => undefined} aoVoltar={() => undefined} />);
  expect(await screen.findByLabelText('Senha do certificado')).toBeTruthy();
  expect(lido(screen.toJSON()).filter((t) => PROIBIDO.test(t))).toEqual([]);
});
