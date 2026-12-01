// A native Windows GUI launcher for the bundled interpreter.
package main

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func run() error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	base := filepath.Dir(exe)
	cmd := exec.Command(filepath.Join(base, "runtime", "pythonw.exe"), "-E", "-s", "-B", "-X", "utf8", filepath.Join(base, "app", "app.py"))
	cmd.Dir = base
	cmd.Env = append(os.Environ(),
		"TCL_LIBRARY="+filepath.Join(base, "runtime", "tcl", "tcl8.6"),
		"TK_LIBRARY="+filepath.Join(base, "runtime", "tcl", "tk8.6"))
	var diagnostic bytes.Buffer
	cmd.Stderr = &diagnostic
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("请先把整个 ZIP 全部解压到同一个文件夹，再双击拾忆.exe。\n\n%v\n%s", err, diagnostic.String())
	}
	return nil
}

func main() {
	if err := run(); err != nil {
		caption, _ := syscall.UTF16PtrFromString("拾忆启动失败")
		detail, _ := syscall.UTF16PtrFromString(err.Error())
		syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(
			0, uintptr(unsafe.Pointer(detail)), uintptr(unsafe.Pointer(caption)), 0x10)
		os.Exit(1)
	}
}
