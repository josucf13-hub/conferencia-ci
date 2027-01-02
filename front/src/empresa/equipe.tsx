// A equipe do escritório e os aparelhos dela. Só o Gestor abre.
import { useState } from 'react';

import { chamar } from '../api';
import { ComPergunta } from '../com-pergunta';
import { Botao, Campo, Opcao } from '../componentes';
import * as br from '../formatos';
import { Aviso, botoes, Dados, Marcar, Placa, Selo, Texto } from '../pecas';
import { API, campoDoErro, Ficha, ListaComFicha, Recados, useAgir, useVoltar, type Linha, type Minha } from './comum';

/** O servidor guarda da equipe só o CPF e o e-mail: o nome aparece quando a pessoa também é motorista da frota. */
function quemE(minha: Minha, cpf: unknown) {
  const nome = minha.motoristas?.find((m) => m.cpf === cpf)?.nome;
  const daEquipe = minha.equipe?.find((m) => m.cpf === cpf);
  if (nome) return br.nomeDePessoa(String(nome));
  return String(daEquipe?.email || (daEquipe?.name === minha.eu?.membro && 'Você') || `CPF ${br.documento(String(cpf))}`);
}

const CAMPOS = { cpf: /CPF/, email: /e-?mail/i };
function Convidar() {
  const [convite, setConvite] = useState<Record<string, string>>({ papel: 'Operador' });
  const [emite, setEmite] = useState(false);
  const { agir, erro, agindo } = useAgir('equipe');
  const voltar = useVoltar();
  const onde = campoDoErro(erro, CAMPOS);
  const convidar = async () => {
    const novo = (m: Minha) => m.equipe?.find((x) => x.cpf === (convite.cpf ?? '').replace(/\D/g, ''))?.name;
    if (await agir(() => chamar(`${API}convidar`, { ...convite, pode_emitir: emite ? 1 : 0 }), 'Convite enviado por e-mail.', { novo })) voltar('equipe');
  };
  return (
    <Ficha titulo="Adicionar pessoa">
      <Campo rotulo="CPF de quem você convida" formato="cpf" valor={convite.cpf} mudar={(v) => setConvite({ ...convite, cpf: v })} erro={onde === 'cpf' ? erro : undefined} />
      <Campo rotulo="E-mail de quem você convida" valor={convite.email} mudar={(v) => setConvite({ ...convite, email: v })} keyboardType="email-address" autoCapitalize="none" erro={onde === 'email' ? erro : undefined} />
      <Opcao texto="Operador" marcada={convite.papel === 'Operador'} aoEscolher={() => setConvite({ ...convite, papel: 'Operador' })} />
      <Opcao texto="Gestor" marcada={convite.papel === 'Gestor'} aoEscolher={() => setConvite({ ...convite, papel: 'Gestor' })} />
      <Texto apoio>O Gestor também muda a equipe, a frota e os dados da Empresa.</Texto>
      <Marcar texto="Pode emitir" marcado={emite} mudar={setEmite} />
      {onde ? null : <Aviso texto={erro} />}
      <Botao e={botoes} ocupado={agindo} texto="Mandar convite" acao={convidar} />
    </Ficha>
  );
}

function FichaDaPessoa({ m, quem, eu }: { m: Linha; quem: string; eu: boolean }) {
  const tela = `equipe/${m.name}`;
  const { agir, erro } = useAgir(tela);
  const voltar = useVoltar();
  const gestor = m.papel === 'Gestor';
  const mudar = (campos: object) => () => agir(() => chamar(`${API}mudar`, { membro: m.name, ...campos }), 'Permissão mudou.');
  return (
    <>
      <Ficha titulo={quem}>
        <Dados linhas={[['CPF', br.documento(String(m.cpf))], ['E-mail', String(m.email || 'Não informado')], ['Papel', String(m.papel)], ['Emite pela Empresa', m.pode_emitir ? 'Sim' : 'Não'], ['Situação', String(m.situacao)]]} />
        {eu ? <Texto apoio>É você. Outro Gestor muda o seu acesso.</Texto> : null}
      </Ficha>
      {eu ? null : (
        <>
          <Placa titulo="O que a pessoa pode">
            <ComPergunta botao
              nome={m.pode_emitir ? `Tirar a emissão de ${quem}` : `Deixar ${quem} emitir`}
              texto={m.pode_emitir ? 'Tirar a emissão' : 'Deixar emitir'}
              depois={m.pode_emitir ? 'A pessoa deixa de emitir pela Empresa.' : 'A pessoa passa a emitir pelo CNPJ da Empresa.'}
              acao={mudar({ pode_emitir: m.pode_emitir ? 0 : 1 })}
            />
            <ComPergunta botao
              nome={gestor ? `Tirar a gestão de ${quem}` : `Tornar ${quem} Gestor`}
              texto={gestor ? 'Tirar a gestão' : 'Tornar Gestor'}
              depois={`A pessoa ${gestor ? 'deixa de' : 'passa a'} mudar a equipe, a frota e os dados da Empresa.`}
              acao={mudar({ papel: gestor ? 'Operador' : 'Gestor' })}
            />
            <Aviso texto={erro} />
            <Recados em={tela} />
          </Placa>
          <Placa>
            <ComPergunta botao
              nome={`Remover ${quem} da equipe`}
              texto="Remover da equipe"
              depois="O acesso à Empresa acaba na hora."
              acao={async () => void ((await agir(() => chamar(`${API}remover`, { membro: m.name }), 'Pessoa removida. O acesso dela acabou agora.', { em: 'equipe' })) && voltar('equipe'))}
            />
          </Placa>
        </>
      )}
    </>
  );
}

export function Equipe({ minha, qual }: { minha: Minha; qual?: string }) {
  return (
    <ListaComFicha
      ver="equipe"
      qual={qual}
      titulo="Equipe do escritório"
      ajuda="Toque em uma pessoa para mudar o que ela pode fazer ou tirá-la da equipe."
      vazio="Convide quem prepara e emite as Notas com você."
      procurar="Procurar pessoa"
      adicionar={{ texto: 'Adicionar pessoa', tela: <Convidar key="novo" /> }}
      itens={(minha.equipe ?? []).map((m) => {
        const quem = quemE(minha, m.cpf);
        const eu = m.name === minha.eu?.membro;
        return {
          id: m.name,
          titulo: quem,
          sub: `${eu && quem !== 'Você' ? 'Você, ' : ''}${m.papel}, ${m.pode_emitir ? 'emite' : 'não emite'}`,
          selo: m.situacao === 'Ativo' ? undefined : <Selo texto={String(m.situacao)} tom="aviso" />,
          procura: `${m.cpf} ${m.email ?? ''}`,
          ficha: <FichaDaPessoa key={m.name} m={m} quem={quem} eu={eu} />,
        };
      })}
    />
  );
}

function FichaDoAparelho({ a, quem }: { a: Linha; quem: string }) {
  const { agir, erro } = useAgir('aparelhos');
  const voltar = useVoltar();
  return (
    <>
      <Ficha titulo={quem}>
        <Dados linhas={[['CPF', br.documento(String(a.cpf))], ['Aparelho', String(a.descricao ?? 'Não informado')], ['Desde', br.data(String(a.registrado_em))]]} />
      </Ficha>
      <Placa>
        <ComPergunta botao
          nome={`Remover o aparelho de ${quem}`}
          texto="Remover aparelho"
          depois="Ele para de emitir na hora."
          acao={async () => void ((await agir(() => chamar(`${API}remover_aparelho`, { nome: a.name }), 'Aparelho removido. A pessoa saiu dos apps e do navegador, e só volta a emitir quando registrar um aparelho.')) && voltar('aparelhos'))}
        />
        <Aviso texto={erro} />
      </Placa>
    </>
  );
}

export function Aparelhos({ minha, qual }: { minha: Minha; qual?: string }) {
  return (
    <ListaComFicha
      ver="aparelhos"
      qual={qual}
      titulo="Aparelhos"
      ajuda="Cada pessoa da equipe emite por um aparelho. Toque em um para ver de quem é ou remover."
      vazio="O aparelho de cada pessoa da equipe aparece aqui quando ela entra para emitir."
      procurar="Procurar aparelho"
      itens={(minha.aparelhos ?? []).map((a) => {
        const quem = quemE(minha, a.cpf);
        return {
          id: a.name,
          titulo: quem,
          sub: `${a.descricao ?? 'Aparelho'}, desde ${br.data(String(a.registrado_em))}`,
          procura: String(a.cpf),
          ficha: <FichaDoAparelho key={a.name} a={a} quem={quem} />,
        };
      })}
    />
  );
}
