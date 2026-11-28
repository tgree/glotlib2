import sys

from PySide6.QtWidgets import QApplication

import glotlib2.pyside6
import glotlib2


SI_PREFIXES = {
    -9  :   'nano',
    -6  :   'micro',
    -3  :   'milli',
    0   :   '',
    3   :   'kilo',
    6   :   'mega',
    9   :   'giga',
    12  :   'tera',
}


class App(glotlib2.GLContextDelegate):
    def __init__(self):
        self.w = glotlib2.pyside6.Window(900, 650, name='PySide6 Test 17',
                                         delegate=self)

        self.plot = self.w.ctx.add_plot(
                limits=(-100, -100, 100, 100),
                h_scaler=glotlib2.tick_scalers.SIScaler(-9, 12),
                v_scaler=glotlib2.tick_scalers.SIScaler(-9, 12))
        self.hline     = self.plot.add_hline(0, color=(0.5, 0.75, 0.5))
        self.vline     = self.plot.add_vline(0, color=(0.5, 0.75, 0.5))
        self.pos_label = self.w.ctx.add_label((0.99, 0.01), '', anchor='SE')

        self.w.show()

    def handle_mouse_moved(self, plot, x, y):
        if plot == self.plot:
            x, y = self.plot.context_to_data(x, y)
            self.hline.set_y_data(y)
            self.vline.set_x_data(x)
            self.pos_label.set_text('%.10f  %.10f' % (x, y))

    def handle_h_tick_factor_changed(self, plot, _old_h_tick_factor):
        if plot == self.plot:
            plot.set_x_label(SI_PREFIXES[plot.h_scaler.units_exp()])

    def handle_v_tick_factor_changed(self, plot, _old_v_tick_factor):
        if plot == self.plot:
            plot.set_y_label(SI_PREFIXES[plot.v_scaler.units_exp()])


def main():
    glotlib2.pyside6.init_backend()
    q_app = QApplication(sys.argv)
    app = App()  # noqa: F841 # pylint: disable=unused-variable
    q_app.exec()


if __name__ == '__main__':
    main()
