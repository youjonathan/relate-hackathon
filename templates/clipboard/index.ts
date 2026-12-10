import { registerRootComponent } from "expo";
import { createElement } from "react";

import App from "./App";

registerRootComponent(() => createElement(App));
