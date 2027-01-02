// O contador do Emitente (#125): convidar, ver quem tem acesso e retirar. API em rota/nucleo/contador.py.
import { useCallback, useRef, useState } from 'react';
import { View } from 'react-native';

import { chamar } from '../api';
import { Carregando, OssoLinhas, OssoPlaca } from '../carregando';
import { Botao, Campo, useAcao } from '../componentes';
import { MARCA } from '../identidade';
import { Aviso, botoes, Coluna, data, Duas, Lista, Placa, Situacao, Tela, Texto, Titulo } from '../pecas';
import { useAoVoltar } from '../reler';
import * as br from '../formatos';

const API = 'rota.nucleo.contador.';
type Acesso = { name: string; emitente: string; razao_social: string; cpf: string; email: string; situacao: string; aceito_em: string | null };

export default function Contadores() {
  const [acessos, setAcessos] = useState<Acesso[]>();
  const [cpf, setCpf] = useState('');
  const [email, setEmail] = useState('');
  const [retirando, setRetirando] = useState('');
  const [aviso, setAviso] = useState('');
  const { erro, ocupado, agir, calado } = useAcao();
  const vez = useRef(0); // a leitura que começou antes de um convite não passa por cima dele

  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const lidos = await chamar(`${API}contadores`);
      if (minha === vez.current) setAcessos(lidos);
    } catch (motivo) {
      if (minha === vez.current) throw motivo;
    }
  }, []);
  useAoVoltar(useCallback(() => calado(ler), [calado, ler]));
  const fazer = (metodo: string, corpo: Record<string, unknown>, ok: string, depois: () => void) =>
    agir(async () => {
      setAviso('');
      const novos = await chamar(API + metodo, corpo);
      vez.current++;
      setAcessos(novos);
      setAviso(ok);
      depois();
    });
  const convidar = () =>
    fazer('convidar', { cpf, email }, 'Convite enviado por e-mail.', () => {
      setCpf('');
      setEmail('');
    });
  const varios = new Set(acessos?.map((a) => a.emitente)).size > 1;

  return (
    <Tela>
      <View style={{ gap: 6 }}>
        <Titulo>Contador</Titulo>
        <Texto>
          O contador vê e baixa os XML, os PDF e a planilha dos seus documentos fiscais, também pelo sistema dele. Ele não emite, não muda nada e não vê Fretes.
        </Texto>
      </View>
      <Aviso texto={erro} />
      <Aviso tom="ok" texto={erro ? '' : aviso} />
      {!acessos && !erro && <Carregando oque="Buscando quem tem acesso"><OssoPlaca><OssoLinhas n={2} /></OssoPlaca></Carregando>}
      {!acessos && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
      {!!acessos && (
        <Duas>
          <Coluna>
            <Placa titulo="Quem tem acesso">
              {!acessos.length && <Texto>Nenhum contador tem acesso.</Texto>}
              {!!acessos.length && (
                <Lista>
                  {acessos.map((a) => (
                    <View key={a.name} style={{ gap: 12 }}>
                      <Situacao
                        situacao={a.situacao === 'Ativo' ? 'Concluído' : 'Convidado'}
                        texto={`${a.email}, CPF ${br.documento(a.cpf)}. ${a.situacao === 'Ativo' ? `Com acesso desde ${data(a.aceito_em ?? '')}` : 'Ainda não aceitou o convite'}${varios ? `, em ${a.razao_social}` : ''}.`}
                      />
                      {retirando === a.name ? (
                        <>
                          <Aviso tom="aviso" texto="O acesso acaba na hora, e as chaves de API dele deixam de valer. Os arquivos que ele já baixou ficam com ele." />
                          <Botao e={botoes} secundario texto={`Sim, retirar o acesso de ${a.email}`} ocupado={ocupado} acao={() => fazer('retirar', { acesso: a.name }, 'Acesso retirado.', () => setRetirando(''))} />
                          <Botao e={botoes} secundario texto="Voltar sem retirar" ocupado={ocupado} acao={() => setRetirando('')} />
                        </>
                      ) : (
                        <Botao e={botoes} secundario texto={`Retirar o acesso de ${a.email}`} ocupado={ocupado} acao={() => setRetirando(a.name)} />
                      )}
                    </View>
                  ))}
                </Lista>
              )}
            </Placa>
          </Coluna>
          <Coluna estreita>
            <Placa titulo="Convidar">
              <Texto>{`Peça ao contador o CPF e o e-mail que ele usa para entrar no ${MARCA.nome}. Se ele ainda não tem conta, cria com esse e-mail.`}</Texto>
              <Campo e={botoes} rotulo="CPF do contador" formato="cpf" valor={cpf} mudar={setCpf} />
              <Campo e={botoes} rotulo="E-mail do contador" valor={email} mudar={setEmail} inputMode="email" />
              <Botao e={botoes} texto="Convidar o contador" ocupado={ocupado} acao={convidar} />
            </Placa>
          </Coluna>
        </Duas>
      )}
    </Tela>
  );
}
