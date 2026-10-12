import { Component, type ReactNode } from "react";
import { CALM } from "../lib/api";

/** 页面某处渲染失败时就地给出平实提示，不让整个界面中断；换页后自动恢复。 */
export class Boundary extends Component<{ resetKey: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidUpdate(previous: { resetKey: string }) {
    if (this.state.failed && previous.resetKey !== this.props.resetKey) this.setState({ failed: false });
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="mx-auto max-w-md px-6 py-24 text-center">
        <p className="text-[15px] font-medium">这个页面暂时没有显示出来</p>
        <p className="mt-2 text-[13px] text-ink-3">{CALM}</p>
        <button className="mt-5 text-[13px] text-accent hover:underline" onClick={() => this.setState({ failed: false })}>
          重新显示
        </button>
      </div>
    );
  }
}
