// A entrada do app instalado, que abre o navegador do celular (entrar-no-app.native.tsx). Na web não existe: a
// tela Entrar pede o CPF e o código ali mesmo.
import type { ComponentType } from 'react';

export type Props = { aoEntrar: (situacao?: string) => void; aoSair: () => void };

export const EntrarNoApp: ComponentType<Props> | undefined = undefined;
