import { Component } from "react";
import { Copy, RotateCcw, TriangleAlert } from "lucide-react";
import { logEvent } from "../logger";

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null, componentStack: "" };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, info) {
    const componentStack = info?.componentStack || "";
    this.setState({ componentStack });
    logEvent({
      level: "error",
      category: "render",
      message: `Render crash in ${this.props.name || "App"}: ${error?.message || String(error)}`,
      data: {
        boundary: this.props.name || "App",
        error,
        componentStack: componentStack.slice(0, 2000),
      },
    });
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null, componentStack: "" });
    if (typeof this.props.onReset === "function") this.props.onReset();
  };

  handleCopy = () => {
    const text = [
      `RedlineDeck Render Error (${this.props.name || "App"})`,
      `Message: ${this.state.error?.message || String(this.state.error)}`,
      "",
      this.state.error?.stack || "",
      "",
      "Component Stack:",
      this.state.componentStack || "",
    ].join("\n");
    navigator.clipboard?.writeText(text).catch(() => {});
  };

  render() {
    if (!this.state.hasError) return this.props.children;

    return (
      <div className="panel error-boundary-panel view-enter" role="alert">
        <div className="panel-head">
          <span className="badge-tag badge-red">
            <TriangleAlert size={13} /> RENDER CRASH
          </span>
          <h2>{this.props.name || "VIEW"} FAILED TO RENDER</h2>
        </div>

        <p className="eb-message">{this.state.error?.message || String(this.state.error)}</p>

        {(this.state.error?.stack || this.state.componentStack) && (
          <pre className="log-box eb-stack">
            {this.state.error?.stack || ""}
            {this.state.componentStack ? `\n\nComponent Stack:${this.state.componentStack}` : ""}
          </pre>
        )}

        <div className="eb-actions">
          <button type="button" className="btn btn-red" onClick={this.handleReset}>
            <RotateCcw size={15} /> RETRY RENDER
          </button>
          <button type="button" className="btn btn-dark" onClick={this.handleCopy}>
            <Copy size={15} /> COPY ERROR REPORT
          </button>
        </div>
      </div>
    );
  }
}
