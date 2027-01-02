// O menu do computador (src/menu.ts e src/lado.tsx): o item atual, o que falta e a etiqueta do Simulado.
import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import { cadastroMudou } from '../src/para-emitir';
import { itemAtual, MENU, menuDe, type Marcas, type Perfil } from '../src/menu';

let mockLargura = 1280;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({
  __esModule: true,
  default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }),
}));

it('marca o item da tela aberta, com e sem parâmetro', () => {
  expect(itemAtual(MENU.cnpj, '/documentos', 'ver=caminhao')?.nome).toBe('Caminhão');
  expect(itemAtual(MENU.cnpj, '/notas', 'situacao=rascunhos')?.nome).toBe('Rascunhos');
  expect(itemAtual(MENU.empresa, '/empresa', 'ver=equipe')?.nome).toBe('Equipe');
  expect(itemAtual(MENU.cnpj, '/notas')?.nome).toBe('Notas');
  expect(itemAtual(MENU.cnpj, '/nota')?.nome).toBe('Notas');
  expect(itemAtual(MENU.cnpj, '/eu')).toBeUndefined(); // quem está usando fica embaixo, fora dos itens
});

const nomes = (perfil: Perfil | undefined, m: Partial<Marcas> = {}) => {
  const { acoes, grupos } = menuDe(perfil, { rascunhos: 0, falta: [], ...m });
  return [...acoes, ...grupos.flatMap((g) => g.itens)].map((i) => i.nome);
};
const EMITIR = ['Caminhão', 'RNTRC', 'Seguro da carga', 'Aparelho que emite'];

it('cada perfil vê só o que serve a ele', () => {
  const notas = ['Início', 'Notas', 'Rascunhos'];
  expect(nomes(undefined)).toEqual([...notas, 'Ajuda']); // até o servidor dizer quem entrou
  expect(nomes('motorista')).toEqual(['Suas viagens', 'Ajuda']);
  expect(nomes('empresa')).not.toContain('Suas viagens');
  expect(nomes('empresa', { viagens: true })).toContain('Suas viagens'); // da equipe e também dirige
  expect(nomes('cnpj')).toEqual(['Criar nota', ...notas, 'Certificado', 'Liberação no estado', ...EMITIR, 'Plano', 'Ajuda']);
  expect(nomes('cpf')).toEqual(['Criar nota', ...notas, 'Vínculo com a CNTA', ...EMITIR, 'Ajuda']);
  expect(nomes('cpf', { cnta: false })).toEqual(['Criar nota', ...notas, 'Só com CPF', 'Caminhão', 'RNTRC', 'Seguro da carga', 'Ajuda']); // Nota Fiscal Fácil
  expect(nomes('empresa', { gestor: true, frota: true })).toEqual(['Criar nota', ...notas, 'Notas preparadas', 'Motoristas', 'Caminhões', 'Equipe', 'Aparelhos', 'Certificado', 'Dados da Empresa', 'Liberação no estado', 'Plano', 'Ajuda']);
  expect(nomes('empresa', { gestor: true })[0]).toBe('Preparar Nota'); // sem caminhão, quem emite é o TAC
  expect(nomes('empresa', { frota: true })).toEqual(['Criar nota', ...notas, 'Notas preparadas', 'Ajuda']); // Operador
});

it.each([
  [1280, true],
  [1024, false], // recolhido: só ícones, com o nome para o leitor de tela
])('em %i px, o menu diz o que falta e a etiqueta do Simulado', async (width, comNome) => {
  mockLargura = width;
  (globalThis as { rota?: unknown }).rota = { marca: 'SIMULADO, SEM VALOR FISCAL' };
  globalThis.fetch = jest.fn(async (url: string) => ({
    ok: true,
    json: async () => ({
      message: url.includes('posso_emitir') // formato de rota.emissor.prontidao.posso_emitir (rota/emissor/test_prontidao.py)
        ? { pode: false, falta: ['certificado', 'rntrc', 'caminhao'], nome: 'Zé da Estrada', caminho: 'Certificado próprio', cnta_ativa: false, emitente: null, certificado: null, liberacao: null, aparelho: null }
        : url.includes('empresa.minha') ? { empresa: null, convites: [] }
        : url.includes('notas.listar') ? { notas: [], quantas: 0, autorizadas: 0, valor_autorizado: 0, achadas: 0, por_situacao: { rascunhos: 2 } }
        : null,
    }),
  })) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/plano' });

  expect(await screen.findByRole('link', { name: 'Certificado, falta' })).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Caminhão, falta' })).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Rascunhos, 2' })).toBeTruthy();
  expect(screen.queryByRole('link', { name: /Contador/ })).toBeNull(); // só quando a função existir
  expect(screen.getByLabelText('SIMULADO, SEM VALOR FISCAL')).toBeTruthy();
  expect(Boolean(screen.queryByText('Nota Fácil Caminhoneiro'))).toBe(comNome);

  await fireEvent.press(screen.getByRole('button', { name: 'Zé da Estrada: dados, tema e sair' }));
  expect(screen.getByRole('link', { name: 'Sair' })).toBeTruthy();
  delete (globalThis as { rota?: unknown }).rota;
});

it('salvo o que faltava, o menu tira o Falta sem trocar de tela', async () => {
  mockLargura = 1280;
  let falta = ['caminhao'];
  globalThis.fetch = jest.fn(async (url: string) => ({
    ok: true,
    json: async () => ({
      message: url.includes('posso_emitir') ? { pode: !falta.length, falta, nome: 'Zé', caminho: 'Certificado próprio', cnta_ativa: false, emitente: null, certificado: null }
        : url.includes('empresa.minha') ? { empresa: null, convites: [] }
        : url.includes('notas.listar') ? { notas: [], quantas: 0, autorizadas: 0, valor_autorizado: 0, achadas: 0, por_situacao: { rascunhos: 0 } }
        : null,
    }),
  })) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/plano' });
  expect(await screen.findByRole('link', { name: 'Caminhão, falta' })).toBeTruthy();
  falta = [];
  await act(async () => cadastroMudou());
  expect(await screen.findByRole('link', { name: 'Caminhão' })).toBeTruthy();
});
